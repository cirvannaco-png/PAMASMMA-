from app.media.adapters import PROVIDER_HOSTS, _safe_output, provider_catalog


def test_composition_provider_catalog_exposes_real_adapter_boundaries() -> None:
    providers = {item["id"]: item for item in provider_catalog()}
    assert {"fal", "json2video", "shotstack", "creatomate", "openmontage_browser"} <= set(providers)
    assert providers["json2video"]["input_format"] == "movie_json"
    assert providers["shotstack"]["input_format"] == "edit_json"
    assert providers["openmontage_browser"]["execution"] == "user_device"


def test_provider_output_urls_are_restricted_to_exact_vendor_hosts() -> None:
    assert _safe_output("json2video", "https://assets.json2video.com/renders/demo.mp4")
    assert _safe_output("shotstack", "https://shotstack-api-stage-output.s3-ap-southeast-2.amazonaws.com/demo.mp4")
    assert _safe_output("creatomate", "https://cdn.creatomate.com/renders/demo.mp4")
    assert _safe_output("json2video", "https://attacker.example/demo.mp4") is None
    assert _safe_output("shotstack", "http://cdn.shotstack.io/demo.mp4") is None
    assert _safe_output("creatomate", "https://evil.cdn.creatomate.com.demo.example/video.mp4") is None
