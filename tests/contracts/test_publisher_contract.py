from mti_digest.adapters.publishing.telegram import TelegramReportPublisher


def test_publisher_is_concrete_adapter_without_legacy_inheritance():
    assert TelegramReportPublisher.__bases__ == (object,)
