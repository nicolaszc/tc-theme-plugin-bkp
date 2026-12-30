import io
import json
import os
import re
import struct
import tempfile
import time
import urllib.parse

import boto3
from botocore.exceptions import ClientError

BUCKET_NAME = os.environ.get("BUCKET_NAME", "tcc-s3-cdn")
MEDIACONVERT_QUEUE_ARN = os.environ.get(
    "MEDIACONVERT_QUEUE_ARN",
    "arn:aws:mediaconvert:us-east-2:937911240887:queues/Default",
)
ALLOWED_PREFIXES = tuple(
    p.strip().strip("/") + "/"
    for p in os.environ.get(
        "ALLOWED_PREFIXES",
        "dev/trans/public/,dev/girls/public/,trans/public/,girls/public/",
    ).split(",")
    if p.strip().strip("/")
)
TEMP_PREFIX = "_wm_tmp/"
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")
VIDEO_EXTS = (".mp4", ".mov", ".m4v", ".webm", ".avi")
THUMBNAIL_REGEX = re.compile(r"-\d+x\d+\.(?:jpg|jpeg|png|webp)$", re.IGNORECASE)
WATERMARK_OPACITY = 0.5
WATERMARK_MARGIN = 15
MAX_LANDSCAPE_BOX = (1280, 720)
MAX_PORTRAIT_BOX = (720, 1280)
WATERMARK_PORTRAIT_RATIO = 0.20
WATERMARK_LANDSCAPE_RATIO = 0.15
WATERMARK_MIN_WIDTH = 64
CLOUDFRONT_DISTRIBUTION_ID = os.environ.get("CLOUDFRONT_DISTRIBUTION_ID", "").strip()

s3_client = boto3.client("s3")
cloudfront_client = None
_WM_KEY_CACHE = {}


def _site_from_key(key):
    parts = key.lstrip("/").split("/")
    if len(parts) >= 2 and parts[0].lower() == "dev":
        candidate = parts[1].lower()
    else:
        candidate = parts[0].lower() if parts else ""
    if candidate == "girls":
        return "girls"
    return "trans"


def _is_allowed_key(key):
    clean_key = key.lstrip("/")
    if not clean_key or clean_key.endswith("/"):
        return False
    if (
        clean_key.startswith(TEMP_PREFIX)
        or clean_key.startswith("assets-converter/")
        or clean_key.lower().endswith("_preview.mp4")
        or THUMBNAIL_REGEX.search(os.path.basename(clean_key))
    ):
        return False
    return any(clean_key.startswith(prefix) for prefix in ALLOWED_PREFIXES)


def _compute_target_dimensions(width, height):
    max_w, max_h = MAX_PORTRAIT_BOX if height > width else MAX_LANDSCAPE_BOX
    if width <= max_w and height <= max_h:
        return width, height
    scale = min(max_w / width, max_h / height)
    return max(1, round(width * scale)), max(1, round(height * scale))


def _invalidate_cloudfront_key(key):
    global cloudfront_client
    if not CLOUDFRONT_DISTRIBUTION_ID:
        return False

    cf_path = "/" + urllib.parse.quote(key.lstrip("/"), safe="/-_.~")
    try:
        if cloudfront_client is None:
            cloudfront_client = boto3.client("cloudfront")
        cloudfront_client.create_invalidation(
            DistributionId=CLOUDFRONT_DISTRIBUTION_ID,
            InvalidationBatch={
                "Paths": {"Quantity": 1, "Items": [cf_path]},
                "CallerReference": f"wm-{int(time.time() * 1000)}-{abs(hash(cf_path))}",
            },
        )
        print(f"CloudFront invalidado: {cf_path}")
        return True
    except Exception as error:
        print(f"No se pudo invalidar CloudFront para {cf_path}: {error}")
        return False


def _compute_watermark_geometry(width, height, aspect_ratio=1.0):
    is_portrait = height > width
    ratio = WATERMARK_PORTRAIT_RATIO if is_portrait else WATERMARK_LANDSCAPE_RATIO
    logo_width = min(width, max(WATERMARK_MIN_WIDTH, round(width * ratio)))
    logo_height = max(1, round(logo_width * aspect_ratio))
    if logo_height > height:
        logo_height = height
        logo_width = (
            max(1, min(width, round(logo_height / aspect_ratio)))
            if aspect_ratio > 0
            else min(width, logo_width)
        )
    logo_x = max(0, round((width - logo_width) / 2))
    logo_y = max(0, round((height - logo_height) / 2))
    return {
        "is_portrait": is_portrait,
        "logo_width": logo_width,
        "logo_height": logo_height,
        "logo_x": logo_x,
        "logo_y": logo_y,
    }


def _watermark_filename(width):
    return "watermark_1280.png" if width > 480 else "watermark_720.png"


def _resolve_watermark_key(bucket, site, width=None, prefer_high_res=False):
    cache_key = (bucket, site, "high" if prefer_high_res else _watermark_filename(width or 720))
    if cache_key in _WM_KEY_CACHE:
        return _WM_KEY_CACHE[cache_key]

    default_order = ("watermark_1280.png", "watermark_720.png", "watermark_480.png")
    if prefer_high_res:
        filenames = default_order
    else:
        primary = _watermark_filename(width or 720)
        filenames = (primary,) + tuple(f for f in default_order if f != primary)

    sites = (site,) if site == "trans" else (site, "trans")
    for candidate_site in sites:
        for filename in filenames:
            candidate_key = f"assets-converter/{candidate_site}/{filename}"
            try:
                s3_client.head_object(Bucket=bucket, Key=candidate_key)
                _WM_KEY_CACHE[cache_key] = candidate_key
                return candidate_key
            except ClientError:
                continue

    return "assets-converter/trans/watermark_1280.png"


def _download_watermark_bytes(bucket, site, wm_key):
    filename = os.path.basename(wm_key)
    cache_path = os.path.join("/tmp", f"{site}_{filename}")
    if os.path.exists(cache_path):
        with open(cache_path, "rb") as f:
            return f.read()

    response = s3_client.get_object(Bucket=bucket, Key=wm_key)
    data = response["Body"].read()
    with open(cache_path, "wb") as f:
        f.write(data)
    return data


def _process_image(bucket, key, site):
    # Lazy import para que los jobs de video sigan funcionando aunque no esté adjunta la layer de Pillow.
    from PIL import Image, ImageOps

    obj = s3_client.get_object(Bucket=bucket, Key=key)
    raw_bytes = obj["Body"].read()

    img = Image.open(io.BytesIO(raw_bytes))
    img = ImageOps.exif_transpose(img)
    has_transparency = img.mode in ("RGBA", "LA") or (
        img.mode == "P" and "transparency" in img.info
    )

    target_w, target_h = _compute_target_dimensions(*img.size)
    if (target_w, target_h) != img.size:
        img = img.resize((target_w, target_h), Image.Resampling.LANCZOS)

    width, height = img.size

    wm_key = _resolve_watermark_key(bucket, site, width, prefer_high_res=True)
    wm_bytes = _download_watermark_bytes(bucket, site, wm_key)

    wm = Image.open(io.BytesIO(wm_bytes)).convert("RGBA")
    bbox = wm.getbbox()
    if bbox:
        wm = wm.crop(bbox)
    aspect_ratio = (wm.height / wm.width) if wm.width else 1.0
    geom = _compute_watermark_geometry(width, height, aspect_ratio)
    wm = wm.resize((geom["logo_width"], geom["logo_height"]), Image.Resampling.LANCZOS)

    alpha = wm.getchannel("A").point(lambda a: round(a * WATERMARK_OPACITY))
    wm.putalpha(alpha)

    canvas = img.convert("RGBA")
    canvas.alpha_composite(wm, dest=(geom["logo_x"], geom["logo_y"]))

    ext = os.path.splitext(key.lower())[1]
    out_buffer = io.BytesIO()
    if ext in (".jpg", ".jpeg"):
        canvas.convert("RGB").save(
            out_buffer,
            format="JPEG",
            quality=88,
            optimize=True,
            progressive=True,
        )
        content_type = "image/jpeg"
    elif ext == ".webp":
        out_img = canvas if has_transparency else canvas.convert("RGB")
        out_img.save(out_buffer, format="WEBP", quality=85, method=4)
        content_type = "image/webp"
    else:
        canvas.save(out_buffer, format="PNG", optimize=True)
        content_type = "image/png"

    orientation = "portrait" if geom["is_portrait"] else "landscape"
    s3_client.put_object(
        Bucket=bucket,
        Key=key,
        Body=out_buffer.getvalue(),
        ContentType=content_type,
        CacheControl="public, max-age=31536000",
        Metadata={
            "watermarked": "true",
            "width": str(width),
            "height": str(height),
            "orientation": orientation,
        },
    )
    print(
        f"Imagen sellada in-place: s3://{bucket}/{key} "
        f"({width}x{height}, {orientation}, wm={wm_key}, "
        f"{geom['logo_width']}x{geom['logo_height']}@{geom['logo_x']},{geom['logo_y']})"
    )
    _invalidate_cloudfront_key(key)
    return {"type": "image", "key": key, "width": width, "height": height}


def _iter_mp4_boxes(stream, start, end):
    pos = start
    while pos + 8 <= end:
        stream.seek(pos)
        header = stream.read(8)
        if len(header) < 8:
            break
        box_size, box_type_bytes = struct.unpack(">I4s", header)
        box_type = box_type_bytes.decode("latin1", errors="ignore")
        header_len = 8

        if box_size == 1:
            ext_header = stream.read(8)
            if len(ext_header) < 8:
                break
            box_size = struct.unpack(">Q", ext_header)[0]
            header_len = 16
        elif box_size == 0:
            box_size = end - pos

        if box_size < header_len or pos + box_size > end:
            break

        yield box_type, pos + header_len, pos + box_size
        pos += box_size


def _parse_tkhd_dimensions(stream, payload_start, payload_end):
    size = payload_end - payload_start
    if size < 84:
        return None
    stream.seek(payload_start)
    version = struct.unpack(">B", stream.read(1))[0]
    stream.read(3)  # flags

    if version == 1:
        if size < 96:
            return None
        stream.seek(payload_start + 52)
    else:
        stream.seek(payload_start + 40)

    # Matriz 3x3 de 32 bits (a, b, u, c, d, v, x, y, w)
    matrix = struct.unpack(">9i", stream.read(36))
    a, b, _, c, d = matrix[0], matrix[1], matrix[2], matrix[3], matrix[4]

    width_fp, height_fp = struct.unpack(">II", stream.read(8))
    width = width_fp // 65536
    height = height_fp // 65536
    if width <= 0 or height <= 0:
        return None

    # Si hay rotación 90°/270°, intercambiar ancho y alto efectivos.
    if a == 0 and d == 0 and (b != 0 or c != 0):
        width, height = height, width
    return width, height


def _parse_mp4_dimensions(file_path):
    file_size = os.path.getsize(file_path)
    with open(file_path, "rb") as stream:
        for box_type, moov_start, moov_end in _iter_mp4_boxes(stream, 0, file_size):
            if box_type != "moov":
                continue
            for child_type, trak_start, trak_end in _iter_mp4_boxes(stream, moov_start, moov_end):
                if child_type != "trak":
                    continue
                for sub_type, sub_start, sub_end in _iter_mp4_boxes(stream, trak_start, trak_end):
                    if sub_type != "tkhd":
                        continue
                    dims = _parse_tkhd_dimensions(stream, sub_start, sub_end)
                    if dims:
                        return dims
    return None, None


def _probe_video_dimensions(bucket, key, metadata):
    meta_w = str(metadata.get("width", "")).strip()
    meta_h = str(metadata.get("height", "")).strip()
    if meta_w.isdigit() and meta_h.isdigit():
        w, h = int(meta_w), int(meta_h)
        if w > 0 and h > 0:
            orientation = str(metadata.get("orientation", "")).strip().lower()
            if orientation == "portrait" and w > h:
                w, h = h, w
            elif orientation == "landscape" and h > w:
                w, h = h, w
            return w, h

    ext = os.path.splitext(key.lower())[1]
    if ext not in (".mp4", ".mov", ".m4v"):
        return None, None

    tmp_path = None
    try:
        fd, tmp_path = tempfile.mkstemp(suffix=ext, dir="/tmp")
        os.close(fd)
        s3_client.download_file(bucket, key, tmp_path)
        return _parse_mp4_dimensions(tmp_path)
    except Exception as error:
        print(f"No se pudieron leer dimensiones de {key}: {error}")
        return None, None
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.remove(tmp_path)


def _process_video(bucket, key, site, metadata):
    width, height = _probe_video_dimensions(bucket, key, metadata)

    if width and height:
        geom = _compute_watermark_geometry(width, height)
        logo_key = _resolve_watermark_key(bucket, site, width)
        logo_width = geom["logo_width"]
        logo_height = geom["logo_height"]
        logo_x = geom["logo_x"]
        logo_y = geom["logo_y"]
    else:
        logo_key = _resolve_watermark_key(bucket, site, 720)
        logo_width = 192
        logo_height = 192
        logo_x = WATERMARK_MARGIN
        logo_y = WATERMARK_MARGIN

    logo_s3_uri = f"s3://{bucket}/{logo_key}"
    base_no_ext = os.path.splitext(key.lstrip("/"))[0]
    destination = f"s3://{bucket}/{TEMP_PREFIX}{base_no_ext}"
    temp_output_key = f"{TEMP_PREFIX}{base_no_ext}_wm.mp4"

    job_settings = {
        "TimecodeConfig": {"Source": "ZEROBASED"},
        "OutputGroups": [
            {
                "Name": "Public Watermark MP4",
                "OutputGroupSettings": {
                    "Type": "FILE_GROUP_SETTINGS",
                    "FileGroupSettings": {"Destination": destination},
                },
                "Outputs": [
                    {
                        "ContainerSettings": {
                            "Container": "MP4",
                            "Mp4Settings": {
                                "CslgAtom": "INCLUDE",
                                "FreeSpaceBox": "EXCLUDE",
                                "MoovPlacement": "PROGRESSIVE_DOWNLOAD",
                            },
                        },
                        "VideoDescription": {
                            "ScalingBehavior": "DEFAULT",
                            "Sharpness": 50,
                            "CodecSettings": {
                                "Codec": "H_264",
                                "H264Settings": {
                                    "InterlaceMode": "PROGRESSIVE",
                                    "RateControlMode": "QVBR",
                                    "QvbrSettings": {"QvbrQualityLevel": 7},
                                    "MaxBitrate": 2500000,
                                    "FramerateControl": "INITIALIZE_FROM_SOURCE",
                                    "CodecProfile": "MAIN",
                                    "CodecLevel": "AUTO",
                                    "SceneChangeDetect": "TRANSITION_DETECTION",
                                },
                            },
                        },
                        "AudioDescriptions": [
                            {
                                "AudioSourceName": "Audio Selector 1",
                                "CodecSettings": {
                                    "Codec": "AAC",
                                    "AacSettings": {
                                        "Bitrate": 96000,
                                        "CodingMode": "CODING_MODE_2_0",
                                        "SampleRate": 48000,
                                    },
                                },
                            }
                        ],
                        "NameModifier": "_wm",
                    }
                ],
            }
        ],
        "Inputs": [
            {
                "FileInput": f"s3://{bucket}/{key}",
                "TimecodeSource": "ZEROBASED",
                "VideoSelector": {"Rotate": "AUTO"},
                "AudioSelectors": {
                    "Audio Selector 1": {"DefaultSelection": "DEFAULT"}
                },
                "ImageInserter": {
                    "InsertableImages": [
                        {
                            "Width": logo_width,
                            "Height": logo_height,
                            "ImageX": logo_x,
                            "ImageY": logo_y,
                            "Layer": 1,
                            "ImageInserterInput": logo_s3_uri,
                            "Opacity": 50,
                        }
                    ]
                },
            }
        ],
    }

    endpoint_url = os.environ["MEDIACONVERT_ENDPOINT"]
    role_arn = os.environ["MEDIACONVERT_ROLE_ARN"]
    region = os.environ.get("AWS_REGION", "us-east-2")

    client_mc = boto3.client("mediaconvert", region_name=region, endpoint_url=endpoint_url)
    response = client_mc.create_job(
        Queue=MEDIACONVERT_QUEUE_ARN,
        Role=role_arn,
        Settings=job_settings,
        UserMetadata={
            "processing_stage": "public_watermark",
            "original_file": key,
            "temp_output_key": temp_output_key,
            "bucket": bucket,
        },
        BillingTagsSource="JOB",
        AccelerationSettings={"Mode": "DISABLED"},
        StatusUpdateInterval="SECONDS_60",
        Priority=0,
    )
    job_id = response["Job"]["Id"]
    print(f"Job público de watermark creado: {job_id} para s3://{bucket}/{key}")
    return {"type": "video", "key": key, "job_id": job_id, "temp_output_key": temp_output_key}


def lambda_handler(event, context):
    print("Evento recibido:", json.dumps(event))
    results = []

    for record in event.get("Records", []):
        bucket = record["s3"]["bucket"]["name"]
        key = urllib.parse.unquote_plus(record["s3"]["object"]["key"], encoding="utf-8")

        if THUMBNAIL_REGEX.search(os.path.basename(key.lstrip("/"))):
            print(f"Thumbnail ignorado (sin watermark): {key}")
            continue

        if not _is_allowed_key(key):
            print(f"Ruta ignorada por prefijo: {key}")
            continue

        ext = os.path.splitext(key.lower())[1]
        if ext not in IMAGE_EXTS and ext not in VIDEO_EXTS:
            print(f"Extensión no soportada, se omite: {key}")
            continue

        head = s3_client.head_object(Bucket=bucket, Key=key)
        metadata = head.get("Metadata", {}) or {}
        if str(metadata.get("watermarked", "")).lower() == "true":
            print(f"Ya tiene sello de agua, se omite (evita loop): {key}")
            continue

        site = _site_from_key(key)
        if ext in IMAGE_EXTS:
            results.append(_process_image(bucket, key, site))
        else:
            results.append(_process_video(bucket, key, site, metadata))

    return {
        "statusCode": 200,
        "body": json.dumps({"processed": results}),
    }
