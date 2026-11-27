"""Business logic: pricing, inventory and checkout."""
from models import Order
from repository import ProductRepository, OrderRepository
from utils import money


def apply_discount(total):
    if total > 1000:
        return total * 0.9
    return total


class CheckoutService:
    def __init__(self, products: ProductRepository, orders: OrderRepository):
        self.products = products
        self.orders = orders

    def price_items(self, items):
        total = 0.0
        for sku, qty in items:
            product = self.products.find(sku)
            total += product.price * qty
        return apply_discount(total)

    def checkout(self, customer, items):
        total = self.price_items(items)
        for sku, qty in items:
            self.products.reduce_stock(sku, qty)
        order = Order(customer, items)
        order.total = total
        self.orders.save(order)
        return money(total)
