# discord_presence.py
import logging
import threading
from customrp_core import Presence, PresenceSession, Button

logger = logging.getLogger(__name__)

class DiscordPresence:
    def __init__(self, application_id=""):
        self.application_id = application_id
        self._session = None
        self._thread = None
        self._running = False
        self._current_presence = None

    def start(self):
        """在后台线程中启动 PresenceSession"""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        try:
            # 初始占位，等待 IDE 调用 update
            initial = self._build_presence()
            self._session = PresenceSession(initial)
            self._session.run()  # 阻塞，直到 stop() 或异常
        except Exception as e:
            logger.warning("Discord Rich Presence 连接失败（Discord 可能未运行）: %s", e)
            self._running = False

    def update(self, details=None, state=None, large_image=None, large_text=None):
        if not self._running:
            return
        new_presence = Presence(
            application_id=self.application_id,
            details=details or "Editando código",
            state=state or "Kingdom IDE",
            large_image=large_image or "",
            large_text=large_text or "Kingdom IDE",
        )
        self._restart_session(new_presence)

    def _restart_session(self, presence):
        if self._session:
            try:
                self._session.stop()
            except Exception:
                pass
        self._session = PresenceSession(presence)
        # 在新的后台线程中运行，避免阻塞调用方
        threading.Thread(target=self._session.run, daemon=True).start()

    def _build_presence(self):
        return Presence(
            application_id=self.application_id,
            details="Iniciando...",
            state="Kingdom IDE",
        )

    def stop(self):
        self._running = False
        if self._session:
            try:
                self._session.stop()
            except Exception:
                pass