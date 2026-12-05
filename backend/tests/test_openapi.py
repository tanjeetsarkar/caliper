from app.main import app


def test_openapi_publishes_core_pydantic_contracts() -> None:
    schema = app.openapi()
    components = schema["components"]["schemas"]
    assert "QueryIntent" in components
    assert "QueryResult" in components
    assert "SecurityContext" in components
    assert "GlossaryTerm" in components
    assert "TimeRange" in components
    accepted = schema["paths"]["/api/v1/query/execute"]["post"]["responses"]["202"]
    assert accepted["content"]["application/json"]["schema"]["$ref"].endswith("/QueryJob")
