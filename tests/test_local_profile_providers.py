from pathlib import Path


def test_local_x_mti_news_uses_its_own_destination_variable() -> None:
    providers = (Path("config/profiles/x-mti-news/providers.toml")).read_text(encoding="utf-8")

    assert 'destination_chat = "${X_MTI_NEWS_DESTINATION_CHAT}"' in providers
