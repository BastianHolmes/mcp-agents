import pytest
from build.order_validator import OrderValidator, ValidationError

@pytest.mark.parametrize("order, expected_errors", [
    ({"order_id": "ORD-001", "items": [{"sku": "SKU-001", "qty": 1}]}, []),
    ({"order_id": "123456", "items": [{"sku": "SKU-001", "qty": 1}]}, []),
    ({"order_id": "ORD-001", "items": {"SKU-001": 1}}, []),
    ({"order_id": "123456", "items": {"SKU-001": 1}}, []),
])
def test_valid_orders(order, expected_errors):
    validator = OrderValidator()
    assert validator.validate(order) == expected_errors

@pytest.mark.parametrize("order_id, expected_error", [
    ("", [ValidationError(code="required", message="order_id is required", field="order_id")]),
    ("12345", [ValidationError(code="invalid", message="order_id must be at least 6 chars", field="order_id")]),
    (None, [ValidationError(code="required", message="order_id is required", field="order_id")]),
])
def test_order_id_errors(order_id, expected_error):
    order = {"order_id": order_id, "items": [{"sku": "SKU-001", "qty": 1}]}
    validator = OrderValidator()
    assert validator.validate(order) == expected_error

@pytest.mark.parametrize("items, expected_error", [
    (None, [ValidationError(code="required", message="items must be present", field="items")]),
    ([], [ValidationError(code="required", message="items must be present", field="items")]),
    ([{"sku": "SKU-001"}], [ValidationError(code="invalid", message="qty must be int > 0", field="items[0].qty")]),
    ([{"qty": 1}], [ValidationError(code="required", message="sku is required", field="items[0].sku")]),
    ([{"sku": "", "qty": 1}], [ValidationError(code="required", message="sku is required", field="items[0].sku")]),
    ([{"sku": "SKU-001", "qty": 0}], [ValidationError(code="invalid", message="qty must be int > 0", field="items[0].qty")]),
])
def test_items_errors(items, expected_error):
    order = {"order_id": "ORD-001", "items": items}
    validator = OrderValidator()
    assert validator.validate(order) == expected_error

@pytest.mark.parametrize("currency, expected_error", [
    ("USD", []),
    ("usd", []),
    ("123", [ValidationError(code="invalid", message="currency must be 3-letter string", field="currency")]),
    ("ABCD", [ValidationError(code="invalid", message="currency must be 3-letter string", field="currency")]),
    (None, []),
])
def test_currency(currency, expected_error):
    order = {"order_id": "ORD-001", "items": [{"sku": "SKU-001", "qty": 1}], "currency": currency}
    validator = OrderValidator()
    assert validator.validate(order) == expected_error

@pytest.mark.parametrize("email, expected_error", [
    ("user@example.com", []),
    ("not_an_email", [ValidationError(code="invalid", message="customer_email must be valid email", field="customer_email")]),
    (None, []),
])
def test_email(email, expected_error):
    order = {"order_id": "ORD-001", "items": [{"sku": "SKU-001", "qty": 1}], "customer_email": email}
    validator = OrderValidator()
    assert validator.validate(order) == expected_error

@pytest.mark.parametrize("order, expected_error", [
    ("not_a_dict", [ValidationError(code="type", message="order must be dict")]),
    ({"order_id": "ORD-001"}, [ValidationError(code="required", message="items must be present", field="items")]),
])
def test_type_errors(order, expected_error):
    validator = OrderValidator()
    assert validator.validate(order) == expected_error