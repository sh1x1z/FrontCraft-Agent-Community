import unittest
from unittest.mock import patch

from engine.provider_config import load_provider_config


class ProviderConfigTests(unittest.TestCase):
    def test_explicit_empty_config_ignores_process_environment(self):
        with patch.dict("os.environ", FRONTCRAFT_PROVIDER="bailian"):
            self.assertEqual(load_provider_config({}).provider, "deepseek")

    def test_deepseek_uses_fixed_responses_endpoint_and_provider_key_name(self):
        config = load_provider_config({"FRONTCRAFT_PROVIDER": "deepseek"})

        self.assertEqual(config.provider, "deepseek")
        self.assertEqual(config.model, "deepseek-flash")
        self.assertEqual(config.base_url, "https://api.deepseek.com")
        self.assertEqual(config.protocol, "responses")
        self.assertEqual(config.request_path, "/responses")
        self.assertEqual(config.api_key_env, "DEEPSEEK_API_KEY")

    def test_bailian_builds_regional_workspace_endpoint_without_accepting_arbitrary_url(self):
        config = load_provider_config({
            "FRONTCRAFT_PROVIDER": "bailian",
            "DASHSCOPE_WORKSPACE_ID": "ws-example",
            "DASHSCOPE_MODEL": "qwen-plus",
        })

        self.assertEqual(config.provider, "bailian")
        self.assertEqual(config.model, "qwen-plus")
        self.assertEqual(
            config.base_url,
            "https://ws-example.cn-beijing.maas.aliyuncs.com/compatible-mode/v1",
        )
        self.assertEqual(config.protocol, "chat_completions")
        self.assertEqual(config.request_path, "/chat/completions")
        self.assertEqual(config.api_key_env, "DASHSCOPE_API_KEY")

    def test_bailian_rejects_missing_workspace_or_model(self):
        with self.assertRaisesRegex(ValueError, "DASHSCOPE_WORKSPACE_ID"):
            load_provider_config({"FRONTCRAFT_PROVIDER": "bailian", "DASHSCOPE_MODEL": "qwen-plus"})
        with self.assertRaisesRegex(ValueError, "DASHSCOPE_MODEL"):
            load_provider_config({"FRONTCRAFT_PROVIDER": "bailian", "DASHSCOPE_WORKSPACE_ID": "ws-example"})

    def test_unknown_provider_and_custom_url_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "供应商"):
            load_provider_config({"FRONTCRAFT_PROVIDER": "custom"})
        with self.assertRaisesRegex(ValueError, "自定义地址"):
            load_provider_config({
                "FRONTCRAFT_PROVIDER": "deepseek",
                "FRONTCRAFT_BASE_URL": "https://example.invalid",
            })


if __name__ == "__main__":
    unittest.main()
