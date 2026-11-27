"""In-memory storage for products and orders."""
from models import Product, Order
from utils import validate_sku


class ProductRepository:
    def __init__(self):
        self.items = {}

    def add(self, sku, name, price, stock):
        sku = validate_sku(sku)
        self.items[sku] = Product(sku, name, price, stock)
        return self.items[sku]

    def find(self, sku):
        return self.items.get(validate_sku(sku))

    def reduce_stock(self, sku, qty):
        product = self.find(sku)
        if product is None or product.stock < qty:
            raise ValueError("out of stock")
        product.stock -= qty


class OrderRepository:
    def __init__(self):
        self.orders = []

    def save(self, order: Order):
        self.orders.append(order)
        return len(self.orders)
