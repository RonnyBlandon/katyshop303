from django.db.models.signals import pre_save, post_save
from django.dispatch import receiver
from .models import Tracking, Order

@receiver(pre_save, sender=Tracking)
def tracking_presave(sender, instance, **kwargs):
    if kwargs.get('raw'):
        return
    if not instance.tracking_link: # We fill the field only if the field is empty
        #Here we set the value of the tracking_link field based on the values ​​of the shipping_company and tracking fields
        instance.tracking_link = instance.shipping_company.tracking_link + instance.tracking


@receiver(post_save, sender=Tracking)
def tracking_postsave(sender, instance, **kwargs):
    if not kwargs.get('raw'):
        # Only a persisted shipment can advance a paid order. The conditional
        # write preserves concurrent refunds/review and ignores a stale instance.
        Order.objects.filter(pk=instance.id_order_id, status='On hold').update(status='Shipped')

