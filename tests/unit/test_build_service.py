def test_port_helpers_detect_source_and_argv_ports():
    """BUG.132: source/argv port detection for mandatory preflight."""
    from app.services.build_service import app_source_port, argv_port

    assert app_source_port("app.run(host='0.0.0.0', port=8000)") == 8000
    assert app_source_port("uvicorn.run('m:app', port=8123)") == 8123
    assert app_source_port("app.listen(5000)") == 5000
    assert argv_port(["python", "-m", "flask", "run", "--port", "5001"]) == 5001
    assert argv_port(["uvicorn", "m:app", "--port=8002"]) == 8002
