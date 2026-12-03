"""Settings dialog for optional API keys, Watch alerts, and scan behavior."""

from __future__ import annotations

import json
from pathlib import Path

from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QVBoxLayout,
)

from ..config import TracerConfig, default_data_dir


class SettingsDialog(QDialog):
    """Dark settings modal saving optional keys to per-user config.json."""

    def __init__(self, config: TracerConfig, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("ExposureTracer Settings & API Keys")
        self.resize(540, 560)
        self._config = config

        root = QVBoxLayout(self)
        root.setSpacing(12)

        hint = QLabel(
            "All API keys are optional. ExposureTracer runs out of the box on free public APIs; "
            "adding keys expands X/LinkedIn/Web coverage and GitHub rate limits."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #94a3b8; font-size: 12px;")
        root.addWidget(hint)

        # API Keys
        api_group = QGroupBox("Optional Search & GitHub API Keys")
        api_form = QFormLayout(api_group)
        self.ed_github = self._secret_input(config.github_token, "ghp_... (raises GitHub limits & enables referrers)")
        self.ed_brave = self._secret_input(config.brave_api_key, "BSA... (fast X/LinkedIn/web index)")
        self.ed_tavily = self._secret_input(config.tavily_api_key, "tvly-...")
        self.ed_serper = self._secret_input(config.serper_api_key, "Serper Google SERP key")
        self.ed_exa = self._secret_input(config.exa_api_key, "Exa search key")
        self.ed_youtube = self._secret_input(config.youtube_api_key, "YouTube Data API v3 key")

        api_form.addRow("GitHub Token:", self.ed_github)
        api_form.addRow("Brave Search Key:", self.ed_brave)
        api_form.addRow("Tavily Key:", self.ed_tavily)
        api_form.addRow("Serper Key:", self.ed_serper)
        api_form.addRow("Exa Key:", self.ed_exa)
        api_form.addRow("YouTube API Key:", self.ed_youtube)
        root.addWidget(api_group)

        # Watch Mode Alerts
        watch_group = QGroupBox("Watch Mode Alerts (Delta Only)")
        watch_form = QFormLayout(watch_group)
        self.ed_discord = self._secret_input(config.discord_webhook_url, "https://discord.com/api/webhooks/...")
        self.ed_tg_token = self._secret_input(config.telegram_bot_token, "123456:ABC-DEF...")
        self.ed_tg_chat = QLineEdit(config.telegram_chat_id)
        self.ed_tg_chat.setPlaceholderText("Telegram chat or channel ID")

        watch_form.addRow("Discord Webhook:", self.ed_discord)
        watch_form.addRow("Telegram Bot Token:", self.ed_tg_token)
        watch_form.addRow("Telegram Chat ID:", self.ed_tg_chat)
        root.addWidget(watch_group)

        # Scan Options
        opt_group = QGroupBox("Scan & Filtering Options")
        opt_form = QFormLayout(opt_group)
        self.cb_confidence = QComboBox()
        self.cb_confidence.addItems(["high", "medium", "low"])
        idx = self.cb_confidence.findText(config.min_confidence)
        if idx >= 0:
            self.cb_confidence.setCurrentIndex(idx)

        self.chk_unshorten = QCheckBox("Resolve shortened links (t.co, lnkd.in, bit.ly)")
        self.chk_unshorten.setChecked(config.unshorten_urls)
        self.chk_indexation = QCheckBox("Pre-check search engine indexation of GitHub URL before scanning")
        self.chk_indexation.setChecked(config.check_indexation)
        self.chk_insights = QCheckBox("Fetch GitHub star velocity & traffic referrers")
        self.chk_insights.setChecked(config.include_github_insights)

        opt_form.addRow("Min Noise Confidence:", self.cb_confidence)
        opt_form.addRow("", self.chk_indexation)
        opt_form.addRow("", self.chk_unshorten)
        opt_form.addRow("", self.chk_insights)
        root.addWidget(opt_group)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._save_and_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    @staticmethod
    def _secret_input(value: str, placeholder: str) -> QLineEdit:
        ed = QLineEdit(value)
        ed.setEchoMode(QLineEdit.PasswordEchoOnEdit)
        ed.setPlaceholderText(placeholder)
        return ed

    def _save_and_accept(self) -> None:
        cfg = self._config
        cfg.github_token = self.ed_github.text().strip()
        cfg.brave_api_key = self.ed_brave.text().strip()
        cfg.tavily_api_key = self.ed_tavily.text().strip()
        cfg.serper_api_key = self.ed_serper.text().strip()
        cfg.exa_api_key = self.ed_exa.text().strip()
        cfg.youtube_api_key = self.ed_youtube.text().strip()
        cfg.discord_webhook_url = self.ed_discord.text().strip()
        cfg.telegram_bot_token = self.ed_tg_token.text().strip()
        cfg.telegram_chat_id = self.ed_tg_chat.text().strip()
        cfg.min_confidence = self.cb_confidence.currentText()
        cfg.check_indexation = self.chk_indexation.isChecked()
        cfg.unshorten_urls = self.chk_unshorten.isChecked()
        cfg.include_github_insights = self.chk_insights.isChecked()

        cfg_dir = default_data_dir()
        cfg_dir.mkdir(parents=True, exist_ok=True)
        cfg_file = Path(cfg_dir) / "config.json"
        payload = cfg.to_template_dict()
        payload.update(
            {
                "github_token": cfg.github_token,
                "brave_api_key": cfg.brave_api_key,
                "tavily_api_key": cfg.tavily_api_key,
                "serper_api_key": cfg.serper_api_key,
                "exa_api_key": cfg.exa_api_key,
                "youtube_api_key": cfg.youtube_api_key,
                "discord_webhook_url": cfg.discord_webhook_url,
                "telegram_bot_token": cfg.telegram_bot_token,
                "telegram_chat_id": cfg.telegram_chat_id,
                "min_confidence": cfg.min_confidence,
                "check_indexation": cfg.check_indexation,
                "unshorten_urls": cfg.unshorten_urls,
                "include_github_insights": cfg.include_github_insights,
            }
        )
        cfg_file.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        self.accept()
