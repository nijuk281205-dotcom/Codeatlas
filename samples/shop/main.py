"""Demo entry point for the sample shop."""
from routes import build_service, handle_checkout


def main():
    service = build_service()
    print(handle_checkout(service, "Asha", [("a1", 2), ("b2", 5)]))


def demo():
    return main()


if __name__ == "__main__":
    main()
