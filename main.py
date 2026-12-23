from pathlib import Path

from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register
from astrbot.core.utils.astrbot_path import get_astrbot_data_path

from .manager import Manager

NAME = "astrbot_plugin_qgroup_manager"


@register(NAME, "Q-Feng-Q", "Q群管理工具", "v0.1.0")
class QGroupManager(Star):
    def __init__(self, context: Context, config=None):
        super().__init__(context)
        self.context = context
        self.config = config if config is not None else {}
        folder = Path(get_astrbot_data_path()) / "plugin_data" / NAME
        folder.mkdir(parents=True, exist_ok=True)
        self.manager = Manager(folder / "audit.db")

    async def classify_word(self, provider, word):
        result = await self.context.llm_generate(
            chat_provider_id=provider,
            prompt=f"判断此动词表示禁言、解除禁言或其他。只输出 mute、release 或 ignore。含糊或否定输出 ignore。动词为「{word}」",
            max_tokens=12,
        )
        return result.completion_text

    @filter.command("群助手")
    async def assistant(self, event: AstrMessageEvent):
        """群助手 帮助、状态、禁言、解禁"""
        if event.get_platform_name() != "aiocqhttp" or not event.get_group_id():
            return
        event.should_call_llm(False)
        event.stop_event()
        args = event.message_str.strip().partition("群助手")[2].split()
        reply = await self.manager.handle(
            event.bot.api.call_action, self.config, int(event.get_self_id()),
            int(event.get_group_id()), int(event.get_sender_id()), event.is_admin(), args,
            getattr(event.message_obj, "message_id", None), self.classify_word
        )
        if reply:
            yield event.plain_result(reply)
