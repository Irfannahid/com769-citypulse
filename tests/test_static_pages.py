import azure.functions as func

import function_app


def call_static_route(file_name):
    user_function = function_app.static_pages._function.get_user_function()
    route_params = {"fileName": file_name} if file_name else {}
    return user_function(func.HttpRequest("GET", f"/{file_name}", body=b"", route_params=route_params))


def test_root_serves_index_html():
    response = call_static_route("")
    assert response.status_code == 200
    assert response.headers["Content-Type"].startswith("text/html")
    assert b"OpenStreetMap" in response.get_body()


def test_path_tricks_are_refused():
    for sneaky_name in ("../function_app.py", "..%2Fhost.json", "missing.html"):
        assert call_static_route(sneaky_name).status_code == 404


def test_health_route_needs_no_cosmos():
    user_function = function_app.health._function.get_user_function()
    response = user_function(func.HttpRequest("GET", "/api/health", body=b""))
    assert response.status_code == 200
    assert b'"status": "ok"' in response.get_body()
