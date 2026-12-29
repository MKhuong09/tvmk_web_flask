(function ($) {

  "use strict";

    // PRE LOADER
    $(window).load(function(){
      $('.preloader').fadeOut(1000); // set duration in brackets    
    });


    //Navigation Section
    $('.navbar-collapse a').on('click',function(){
      $(".navbar-collapse").collapse('hide');
    });


    // Owl Carousel
    if ($.fn.owlCarousel) {
      $('.owl-carousel').owlCarousel({
        animateOut: 'fadeOut',
        items:1,
        loop:true,
        autoplay:true,
      });
    }


    // PARALLAX EFFECT
    if ($.stellar) $.stellar();


    // SMOOTHSCROLL
    $(function() {
      $('.navbar-default a, #home a, footer a').on('click', function(event) {
        var $anchor = $(this);
          $('html, body').stop().animate({
            scrollTop: $($anchor.attr('href')).offset().top - 49
          }, 1000);
            event.preventDefault();
      });
    });  


    // WOW ANIMATION
    if (window.WOW) new WOW({ mobile: false }).init();

})(jQuery);
