"""Data models for the shop."""


class Product:
    def __init__(self, sku, name, price, stock):
        self.sku, self.name, self.price, self.stock = sku, name, price, stock


class Order:
    def __init__(self, customer, items):
        self.customer, self.items, self.total = customer, items, 0.0
