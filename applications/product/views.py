from django.views.generic import ListView, DetailView
from django.core.paginator import Paginator
from django.db.models import Prefetch
# import models
from .models import Product, Category, ProductImage
from .sanitization import sanitize_description
from applications.cart.integrity import available_limit
from applications.points.models import PointsSetting
# Create your views here.
class StoreView(ListView):
    template_name = 'product/store.html'
    model = Product
    context_object_name = 'products'
    paginate_by = 15
    ordering = '-modified'

    def get_queryset(self):
        kword = (self.request.GET.get("kword") or '').strip()
        products = Product.objects.search_product_trgm(kword)
        if products is None:
            if kword:
                return Product.objects.none()
            products = Product.objects.filter(active=True).order_by('-created')
        return products.prefetch_related(Prefetch(
            'product_image', queryset=ProductImage.objects.order_by('pk'), to_attr='display_images'))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['categories'] = Category.objects.all()
        context['search_term'] = (self.request.GET.get('kword') or '').strip()
        return context


class ProductView(DetailView):
    template_name = 'product/product.html'
    model = Product

    def get_queryset(self):
        return Product.objects.filter(active=True).prefetch_related(
            Prefetch('product_image', queryset=ProductImage.objects.order_by('pk'),
                     to_attr='display_images'), 'category')

    def get_context_data(self, **kwargs):
        # We add to the context the points that can be earned if you buy the product
        points_setting = PointsSetting.objects.get_point_setting()
        context = super(ProductView, self).get_context_data(**kwargs)
        product = self.object
        context['product_points'] = round(product.price * points_setting.earning_points_rate) if points_setting else 0
        context['purchase_limit'] = available_limit(product)
        context['description_html'] = sanitize_description(product.description)
        return context
    


class CategoryView(DetailView):
    template_name = 'product/category.html'
    model = Category

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        list_product = Product.objects.products_by_category(self.kwargs['slug']).order_by(
            '-modified').prefetch_related(Prefetch(
                'product_image', queryset=ProductImage.objects.order_by('pk'), to_attr='display_images'))
        paginator = Paginator(list_product, 15)
        page = self.request.GET.get('page')
        context['products'] = paginator.get_page(page)
        context['categories'] = Category.objects.all()
        context['current_category'] = self.object
        return context
