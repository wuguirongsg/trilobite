from inknote_agent.tools.image_generation import (
    _aliyun_prepare_request,
    _aliyun_result_url,
)


def test_wan26_upgrades_legacy_image_synthesis_url_and_uses_messages():
    endpoint, payload, async_mode = _aliyun_prepare_request(
        model="wan2.6-t2i",
        configured_endpoint="https://dashscope.aliyuncs.com/api/v1/services/aigc/text2image/image-synthesis",
        prompt="一间花店",
        aspect_ratio="1:1",
    )

    assert endpoint.endswith("/api/v1/services/aigc/image-generation/generation")
    assert async_mode is True
    assert payload["model"] == "wan2.6-t2i"
    assert payload["input"]["messages"][0]["content"][0]["text"] == "一间花店"
    assert "prompt" not in payload["input"]
    assert payload["parameters"]["size"] == "1280*1280"


def test_legacy_wanx_keeps_image_synthesis_and_prompt_body():
    endpoint, payload, async_mode = _aliyun_prepare_request(
        model="wanx2.1-t2i-turbo",
        configured_endpoint="",
        prompt="一只猫",
        aspect_ratio="16:9",
    )

    assert endpoint.endswith("/api/v1/services/aigc/text2image/image-synthesis")
    assert async_mode is True
    assert payload["input"] == {"prompt": "一只猫"}
    assert payload["parameters"]["size"] == "1280*720"


def test_wan26_reads_image_url_from_choices():
    url = _aliyun_result_url(
        {
            "task_status": "SUCCEEDED",
            "choices": [
                {
                    "message": {
                        "content": [{"type": "image", "image": "https://oss.example/a.png"}]
                    }
                }
            ],
        }
    )
    assert url == "https://oss.example/a.png"
