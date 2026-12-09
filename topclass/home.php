<?php

/**
 * Template Name: Home
 *
 * @link https://developer.wordpress.org/themes/basics/template-hierarchy/
 *
 * @package Bootscore
 * @version 6.0.0
 */

// Exit if accessed directly
defined('ABSPATH') || exit;

get_header();
        
?>
    <div class="text-light <?php echo (is_mobile_device()) ?  'swiper overflow-x-hidden' :  'container' ; ?>">    
      <div class="<?php echo (is_mobile_device()) ?  'swiper-wrapper' :  'profiles-grid ' ; ?> mt-4">
        <?php 
        // Bring the users allready queried only with the necesary data
        $users = $GLOBALS['queried_users'];    
        if(!empty($users)):
          foreach ($users as $user) :
            // Store data in more friendly variables
            $user_name = $user['user_name'];           
            $user_id = $user['user_id'];
            $user_slug = $user['user_slug'];                       
            
            // Get user ACF fileds
            $user_image = get_field('vendor_image', $user_id);
            $user_district = get_field('vendor_districts', $user_id);
            $user_price = get_field('vendor_price', $user_id);
            $user_phone = get_field('vendor_phone', $user_id);
            $user_availability = get_field('vendor_availability', $user_id);
            $user_shows_map = get_field('vendor_shows_map', $user_id);
            $user_google_map = get_field('vendor_google_map', $user_id);   

            // User URL structure
            $user_url = esc_url(home_url('/modelo/' . $user_slug));
            
            // Conditionally draw cards upon the existance of basic data
            if( $user_name/*  && $user_image */  && $user_slug  && $user_price && $user_district['value'] ):

              $user_image_url = $user_image['sizes']['custom-card-avatar'];

              $used_districts[$user_district['value']] = $user_district['label']; // Add the district to the used districts array

              $share_text = urlencode('Conoce a ' . $user_name . ' en TopClass 👀');
      
          ?>
            <div id="<?php echo $user_slug; ?>" class="card-wrapper <?php echo (is_mobile_device()) ?  'swiper-slide' :  'profile-item' ; ?> <?php if($user_district['value']) echo esc_attr($user_district['value']) ?>">                    
              <div class="card border-0 position-relative">

                <div class="card-header position-relative p-0 border border-0">

                  <a href="<?php if($user_url) echo $user_url ;?>"><img src="<?php echo $user_image_url; ?>" class="card-img-top" loading="lazy" alt="<?php if($user_name) echo $user_name; ?>"></a>
                  <div id="card-availability" class="position-absolute"><i class="availability fa-solid fa-circle <?php if($user_availability) echo esc_attr($user_availability['value']); ?>" ></i></div>
                
                </div>
               
                <div class="card-body position-absolute w-100 d-flex align-items-start justify-content-between flex-column">
                    <h5 class="card-title nombre text-white mb-0 d-flex justify-content-center align-items-center w-100">

                      <a class="me-1 pe-auto d-flex" href="https://api.whatsapp.com/send?phone=<?php echo $user_phone; ?>&text=Hola <?php if($user_name) echo $user_name; ?>, ¿cómo estás? me podrías contar de tu servicio porfavor" target="_blank">
                        
                        <span class="atribute-icon position-relative me-1">
                          <i class="fa-brands fa-whatsapp"></i>
                          <i class="fa-solid fa-phone"></i>
                        </span>

                        <span class="d-none"><?php if($user_phone) echo split_phone($user_phone); ?></span>
                        <span><?php if($user_name) echo $user_name; ?> </span>

                      </a>
                
                    </h5>

                    <div class="card-text d-flex align-items-center justify-content-center w-100">
                      
                      <div class="card-actions position-relative d-flex mt-2"> 

                        <?php if($user_shows_map) { ?>

                          <a href="#home-page-map" class="glightbox card-map-trigger d-flex w-100 ps-3 pe-2 rounded-start-pill" style="background: rgba(255, 255, 255, .25); font-size: .75rem; margin-right: 1px; cursor: pointer;" data-lat="<?php if ($user_google_map['lat']) echo esc_attr($user_google_map['lat']); ?>" data-lng="<?php if ($user_google_map['lng']) echo esc_attr($user_google_map['lng']); ?>" data-type="inline">                            
                            <i class="fa-solid fa-location-dot pe-none" style="font-size: 1rem"></i>                      
                            <span class="action-label pe-none show"><?php if($user_district) echo esc_attr($user_district['label']); ?></span>
                          </a> 
                          
                        <?php }else { ?>

                          <span class="card-map-icon d-flex align-items-center w-100 ps-3 pe-2 rounded-start-pill" style="background: rgba(255, 255, 255, .25); font-size: .75rem; margin-right: 1px; cursor: pointer;" >                            
                            <i class="fa-solid fa-location-dot pe-none" style="font-size: 1rem"></i>                      
                            <span class="action-label pe-none show"><?php if($user_district) echo esc_attr($user_district['label']); ?></span> 
                          </span>

                        <?php } ?>

                        <a href="javascript:void(0)" class="price-btn px-2" style="background: rgba(255, 255, 255, .25); font-size: .75rem; margin-right: 1px;">

                          <span class="atribute-icon pe-none">
                            <i class="fa-solid fa-tag pe-none"></i>
                          </span>
                          <span class="action-label pe-none">$<span class="precio"><?php if($user_price) echo number_format($user_price, 0, ',', '.'); ?></span>/hr</span>

                        </a>

                      

                          <div class="share-btn d-flex align-items-center ps-2 pe-3 rounded-end-pill" style="background: rgba(255, 255, 255, .25); font-size: .75rem; cursor: pointer;">
                            <i class="fa-solid fa-share iconOpen pe-none" style="font-size: 1rem"></i>
                            <span class="share-options action-label d-flex">
                              <a class="text-white ms-2" href="<?php echo 'https://twitter.com/intent/tweet?text=' .$share_text. '&url='. $user_url; ?>" target="_blank" >
                                <i class="fa-brands fa-x-twitter pe-none" style="font-size: 1rem; opacity: .5"></i>
                              </a>
                              <a class="text-white mx-2" href="https://www.facebook.com/sharer/sharer.php?u=<?php if($user_url) echo $user_url; ?>" target="_blank" >
                                <i class="fa-brands fa-telegram pe-none" style="font-size: 1.1rem; opacity: .5"></i>
                              </a>
                              <a class="text-white me-1" href="https://api.whatsapp.com/send?text=<?php if($user_url) echo $share_text . '%20' . $user_url; ?>" target="_blank" >
                                <i class="fa-brands fa-whatsapp pe-none text-white position-relative" style="font-size: 1.2rem; opacity: .5"></i>
                              </a>
                            </span>
                          </div>                     

                      </div>
                    </div>
                  
                </div>
              </div> 
            </div>              
            <?php
            endif; // Check if all fields are set                  
          endforeach;         
        else:
          echo '<p>No users found</p>';
      endif;      
      ?>  
      </div>  
      <div class="<?php echo (is_mobile_device()) ?  'swiper-button-next opacity-50':'d-none' ?>"><i class="fa-solid fa-chevron-right"></i></div>
      <div class="<?php echo (is_mobile_device()) ?  'swiper-button-prev ms-3 opacity-50':'d-none' ?>"><i class="fa-solid fa-chevron-left"></i></div>     
    
      

    </div>
    
<?php
asort($used_districts); 

// Create a select dropdown for the used districts 
echo '<div id="district-filter-group">';                            
echo  '<button class="btn btn-primary rounded-pill me-2 mb-3" type="input" data-value="*">Todas</button>';
foreach ($used_districts as $value => $label) {
    echo '<button class="btn btn-primary rounded-pill me-2 mb-3" type="input" data-value=".'. esc_attr($value) .'">' . esc_html($label) . '</button>';
}
echo '</div>';

get_footer();