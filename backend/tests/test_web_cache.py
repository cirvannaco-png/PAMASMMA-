from app.web_intelligence import service


def test_public_cache_is_bounded_and_returns_copies(monkeypatch):
    service._PUBLIC_CACHE.clear()
    service._public_cache_set("test:key", {"results": [{"title": "Public"}]})
    first = service._public_cache_get("test:key")
    assert first is not None
    first["results"][0]["title"] = "mutated"
    second = service._public_cache_get("test:key")
    assert second == {"results": [{"title": "Public"}]}


def test_public_cache_expires(monkeypatch):
    service._PUBLIC_CACHE.clear()
    monkeypatch.setattr(service.time, "monotonic", lambda: 10.0)
    service._public_cache_set("test:expiry", {"ok": True})
    monkeypatch.setattr(service.time, "monotonic", lambda: 191.0)
    assert service._public_cache_get("test:expiry") is None


def test_public_cache_evicts_oldest():
    service._PUBLIC_CACHE.clear()
    original_limit = service._PUBLIC_CACHE_MAX_ENTRIES
    service._PUBLIC_CACHE_MAX_ENTRIES = 2
    try:
        service._public_cache_set("one", {"n": 1})
        service._public_cache_set("two", {"n": 2})
        service._public_cache_set("three", {"n": 3})
        assert service._public_cache_get("one") is None
        assert service._public_cache_get("two") == {"n": 2}
        assert service._public_cache_get("three") == {"n": 3}
    finally:
        service._PUBLIC_CACHE_MAX_ENTRIES = original_limit
        service._PUBLIC_CACHE.clear()

