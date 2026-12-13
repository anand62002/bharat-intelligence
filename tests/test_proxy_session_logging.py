"""The proxy URL's password must never reach the logs (Railway keeps them)."""
import importlib
import logging


def test_fixie_log_line_has_host_but_no_password(monkeypatch, caplog):
    monkeypatch.delenv("SCRAPERAPI_KEY", raising=False)
    monkeypatch.setenv("FIXIE_URL", "http://fixie:s3cretPass@criterium.usefixie.com:80")
    import data.proxy_session as ps
    with caplog.at_level(logging.INFO, logger="data.proxy_session"):
        importlib.reload(ps)
    assert "criterium.usefixie.com:80" in caplog.text
    assert "s3cretPass" not in caplog.text
    monkeypatch.delenv("FIXIE_URL")
    importlib.reload(ps)


def test_proxy_host():
    from data.proxy_session import _proxy_host
    assert _proxy_host("http://u:p@h.example:8080") == "h.example:8080"
    assert _proxy_host("") == "?"
