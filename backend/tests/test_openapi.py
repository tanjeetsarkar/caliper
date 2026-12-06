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
    export_accepted = schema["paths"]["/api/v1/exports/csv"]["post"]["responses"]["202"]
    assert export_accepted["content"]["application/json"]["schema"]["$ref"].endswith("/QueryJob")
    assert "/api/v1/drafts/{draft_id}/preview" in schema["paths"]
    for path in ("/api/v1/versions/{sha}/make-live", "/api/v1/dashboards/import", "/api/v1/charts"):
        assert path in schema["paths"]
