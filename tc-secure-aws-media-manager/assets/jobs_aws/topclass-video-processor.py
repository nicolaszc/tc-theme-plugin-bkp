import json
import os
import boto3
from botocore.exceptions import ClientError
import urllib.parse

PRIVATE_PREFIXES = (
    "dev/trans/private/",
    "dev/girls/private/",
    "trans/private/",
    "girls/private/",
)


def _is_private_key(key):
    clean_key = key.lstrip("/")
    if not clean_key or clean_key.endswith("/"):
        return False
    return any(clean_key.startswith(prefix) for prefix in PRIVATE_PREFIXES)


def _site_from_key(key):
    parts = key.lstrip("/").split("/")
    if len(parts) >= 2 and parts[0].lower() == "dev":
        candidate = parts[1].lower()
    else:
        candidate = parts[0].lower() if parts else ""
    if candidate == "girls":
        return "girls"
    return "trans"


def _resolve_asset_uri(s3_client, bucket, site, filename):
    candidate_key = f"assets-converter/{site}/{filename}"
    if site == "trans":
        return f"s3://{bucket}/{candidate_key}"
    try:
        s3_client.head_object(Bucket=bucket, Key=candidate_key)
        return f"s3://{bucket}/{candidate_key}"
    except ClientError:
        return f"s3://{bucket}/assets-converter/trans/{filename}"


def lambda_handler(event, context):
    print("Evento recibido: " + json.dumps(event))
    s3_client = boto3.client('s3')
    
    for record in event['Records']:
        bucket = record['s3']['bucket']['name']
        key = urllib.parse.unquote_plus(record['s3']['object']['key'], encoding='utf-8')

        if not _is_private_key(key):
            print(f"Ruta ignorada (no es private): {key}")
            continue

        if not key.lower().endswith(('.mp4', '.mov', '.avi', '.m4v', '.webm')):
            print(f"El archivo {key} no es un video compatible o es un directorio, se omite.")
            continue

        response = s3_client.head_object(Bucket=bucket, Key=key)
        metadata = response['Metadata']
            
        print(f"Procesando video: {key} en el bucket: {bucket}")
        
        input_file = f"s3://{bucket}/{key}"
        base_key_tuple = os.path.splitext(key)
        base_key = base_key_tuple[0] # Extraemos el string limpio del path sin extensión
        
        # ==========================================================
        # NUEVO DESTINO UNIFICADO EN SUB-CARPETA /hls/
        # ==========================================================
        directorio_padre = os.path.dirname(key)
        nombre_archivo = os.path.basename(base_key)
        output_destination = f"s3://{bucket}/{directorio_padre}/hls/{nombre_archivo}"

        # ==========================================
        # DRECIBE ORIENTACIÓN Y RESOLUCIÓN
        # ==========================================
        width = int(metadata['width'])
        height = int(metadata['height'])

        # Directo: 1 si es portrait, 0 para cualquier otro caso (landscape)
        is_portrait = 1 if metadata['orientation'] == 'portrait' else 0
        site = _site_from_key(key)

        if width > 720:
            logo_file = "watermark_1280.png"
        elif 480 < width <= 720:
            logo_file = "watermark_720.png"
        else:
            logo_file = "watermark_480.png"

        logo = _resolve_asset_uri(s3_client, bucket, site, logo_file)

        logo_width = round(width * .1) if is_portrait else round(width * .05)
        logo_height = logo_width
        logo_x = width-(logo_width + 15)
        logo_y = 15

        if is_portrait:
            intro_path = _resolve_asset_uri(s3_client, bucket, site, "intro-portrait.mp4")
            outro_path = _resolve_asset_uri(s3_client, bucket, site, "outro-portrait.mp4")
        else:
            intro_path = _resolve_asset_uri(s3_client, bucket, site, "intro-landscape.mp4")
            outro_path = _resolve_asset_uri(s3_client, bucket, site, "outro-landscape.mp4")

        video_width = width
        video_height = height

        # ==========================================
        # 2. CONFIGURACIÓN DEL JOB DE MEDIACONVERT
        # ==========================================
        job_settings = {
            "TimecodeConfig": {
                "Source": "ZEROBASED"
            },
            "OutputGroups": [
                {
                    "Name": "CMAF",
                    "Outputs": [
                        {
                            # OUTPUT 1: EL VIDEO FRAGMENTADO
                            "ContainerSettings": {
                                "Container": "CMFC",
                                "CmfcSettings": {
                                    "AudioRenditionSets": "main"
                                }
                            },
                            "VideoDescription": {
                                "Width": video_width,
                                "Height": video_height,
                                "ScalingBehavior": "DEFAULT",
                                "Sharpness": 100,
                                "CodecSettings": {
                                    "Codec": "H_264",
                                    "H264Settings": {
                                        "MaxBitrate": 2000000,
                                        "RateControlMode": "QVBR",
                                        "AdaptiveQuantization": "AUTO",
                                        "SceneChangeDetect": "TRANSITION_DETECTION",
                                        "Softness": 1,
                                        "QvbrSettings": {
                                            "QvbrQualityLevel": 10
                                        }
                                    }
                                },
                                "AfdSignaling": "NONE",
                                "RespondToAfd": "NONE"                              
                            },
                            "NameModifier": "-video"
                        },
                        {
                            # OUTPUT 2: EL AUDIO FRAGMENTADO
                            "ContainerSettings": {
                                "Container": "CMFC",
                                "CmfcSettings": {}
                            },
                            "AudioDescriptions": [
                                {
                                    "AudioSourceName": "Audio Selector 1",
                                    "CodecSettings": {
                                        "Codec": "AAC",
                                        "AacSettings": {
                                            "Bitrate": 96000,
                                            "CodingMode": "CODING_MODE_2_0",
                                            "SampleRate": 48000
                                        }
                                    },
                                    "StreamName": "main"
                                }
                            ],
                            "NameModifier": "-audio"
                        }
                    ],
                    "OutputGroupSettings": {
                        "Type": "CMAF_GROUP_SETTINGS",
                        "CmafGroupSettings": {
                            "WriteDashManifest": "ENABLED",
                            "SegmentLength": 6,
                            "Destination": output_destination,
                            "DestinationSettings": {
                                "S3Settings": {
                                    "StorageClass": "STANDARD"
                                }
                            },
                            "FragmentLength": 2,
                            "SegmentControl": "SEGMENTED_FILES",
                            "MpdProfile": "MAIN_PROFILE",
                            "DashManifestStyle": "FULL",
                            "WriteSegmentTimelineInRepresentation": "ENABLED",
                            "SegmentLengthControl": "EXACT",
                            "ManifestDurationFormat": "FLOATING_POINT",
                            "MinFinalSegmentLength": 1
                        }
                    }
                }
            ],
            "FollowSource": 2,
            "Inputs": [ 
                {
                    "VideoGenerator": {
                    "Duration": 1000
                    }
                },
                {                
                    # Input 0: Intro Inicial mapeando tu nuevo formato nativo IMSC
                    "VideoSelector": {},
                    "TimecodeSource": "ZEROBASED",
                    "FileInput": intro_path
                },
                {
                    "VideoGenerator": {
                    "Duration": 1000
                    }
                },
                {
                    "AudioSelectors": {
                        "Audio Selector 1": {
                            "DefaultSelection": "DEFAULT",
                            "SelectorType": "HLS_RENDITION_GROUP",
                            "HlsRenditionGroupSettings": {
                                "RenditionGroupId": "main",
                                "RenditionName": "main"
                            }
                        }
                    },
                    "VideoSelector": {},
                    "TimecodeSource": "ZEROBASED",
                    "ImageInserter": {
                        "InsertableImages": [
                            {
                                "Width": logo_width,
                                "Height": logo_height,
                                "ImageX": logo_x,
                                "ImageY": logo_y,
                                "Layer": 1,
                                "ImageInserterInput": logo,
                                "Opacity": 50
                            }
                        ]
                    },
                    "FileInput": input_file
                },
                {
                    "VideoGenerator": {
                    "Duration": 1000
                    }
                },
                {
                    # Input 2: Intro final (salida limpia)
                    "VideoSelector": {},
                    "TimecodeSource": "ZEROBASED",
                    "FileInput": outro_path
                },
                {
                    "VideoGenerator": {
                    "Duration": 1000
                    }
                }
            ]
        }
        
        try:
            endpoint_url = os.environ['MEDIACONVERT_ENDPOINT']
            role_arn = os.environ['MEDIACONVERT_ROLE_ARN']
            
            client_mc = boto3.client('mediaconvert', region_name=os.environ['AWS_REGION'], endpoint_url=endpoint_url)
            
            response = client_mc.create_job(
                Queue=f"arn:aws:mediaconvert:us-east-2:937911240887:queues/Default",
                Role=role_arn,
                Settings=job_settings,
                UserMetadata={
                    "original_file": key,
                    "product_id": str(metadata.get("product_id", "")).strip(),
                    "processing_stage": "source"
                },
                BillingTagsSource="JOB",
                AccelerationSettings={"Mode": "DISABLED"},
                StatusUpdateInterval="SECONDS_60",
                Priority=0
            )
            
            job_id = response['Job']['Id']
            print(f"Trabajo creado exitosamente. ID: {job_id}")
            
        except Exception as e:
            print(f"Error al crear el trabajo o limpiar el archivo: {str(e)}")
            raise e

    return {
        'statusCode': 200,
        'body': json.dumps('Proceso completado, job principal creado.')
    }

