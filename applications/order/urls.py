from django.urls import path
from . import views
from django.views.decorators.csrf import csrf_exempt

app_name = "order_app"

urlpatterns = [
    path('payment/<uuid:attempt_id>/status/', views.PaymentStatus, name='payment_status'),
    path('payment/<uuid:attempt_id>/result/', views.PaymentResult, name='payment_result'),
    path(
        'checkout/', 
        views.CheckoutView.as_view(), 
        name='checkout'
        ),
    path(
        'paypal-payment/<uuid:attempt_id>/',
        views.CapturePaypalPayment,
        name='capture_paypal_payment'
        ),
    path('paypal-payment/<uuid:attempt_id>/result/',
         views.PaypalPaymentResult, name='paypal_payment_result'),
    path('paypal-payment/', views.LegacyPaypalReturn, name='legacy_paypal_return'),
    path('webhook-paypal/', csrf_exempt(views.WebhookPaypalView), name='webhook_paypal'),
    path('payment-retry/<uuid:attempt_id>/', views.RetryPaymentView,
         name='retry_payment'),
    path(
        'webhook-stripe/',
        csrf_exempt(views.WebhookStripeView),
        name='webhook_stripe'
        ),
]
