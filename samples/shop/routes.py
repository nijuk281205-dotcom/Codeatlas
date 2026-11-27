"""HTTP-style entry points (presentation layer)."""
from services import CheckoutService
from repository import ProductRepository, OrderRepository


def build_service():
    products = ProductRepository()
    products.add("a1", "Pen", 50.0, 100)
    products.add("b2", "Notebook", 250.0, 40)
    return CheckoutService(products, OrderRepository())


def handle_checkout(service, customer, items):
    receipt = service.checkout(customer, items)
    return {"customer": customer, "total": receipt}
