class DummyNotifier:
    def __init__(self, sink):
        self.sink = sink
    def send(self, text: str):
        self.sink.append(text)

class WatchCore:
    def __init__(self, notifier, epsilon_pct: float, poll_seconds: int, confirm_seconds: int):
        self.notifier = notifier
        self.epsilon_pct = epsilon_pct
        self.poll_seconds = poll_seconds
        self.confirm_seconds = confirm_seconds
        self.last_balance = None
        self.last_equity = None
        self.last_floating = None
        self.in_trade = False
        self.in_trade_since = None
        self.flag_on_counter = 0
        self.flag_off_counter = 0

    def _now(self):
        # simple counter-based fake time for tests
        import time
        return time.time()

    def process_sample(self, bal: float, eq: float):
        from datetime import datetime, timedelta
        if bal is None or eq is None:
            return
        floating = (eq - bal)
        eps_money = bal * (self.epsilon_pct / 100.0)
        # on/off with confirmation
        if abs(floating) > eps_money:
            self.flag_on_counter += self.poll_seconds
            self.flag_off_counter = 0
            if not self.in_trade and self.flag_on_counter >= self.confirm_seconds:
                self.in_trade = True
                self.in_trade_since = self._now()
                self.notifier.send(f"🟢 В рынке: floating {floating:+.2f} ({(floating/bal)*100:.2f}%)")
        else:
            self.flag_off_counter += self.poll_seconds
            self.flag_on_counter = 0
            if self.in_trade and self.flag_off_counter >= self.confirm_seconds:
                self.in_trade = False
                dur_secs = (self._now() - self.in_trade_since) if self.in_trade_since else 0
                mins = int(dur_secs // 60)
                self.notifier.send(f"🔚 Вышел из рынка. Длительность {mins} мин.")
                self.in_trade_since = None
        # events
        if self.last_balance is not None and self.last_equity is not None:
            delta_bal = bal - self.last_balance
            delta_float = floating - self.last_floating
            if abs(delta_bal) < 1e-6 and delta_float <= -max(eps_money, abs(self.last_balance)*0.0001):
                if self.in_trade or abs(floating) > eps_money:
                    self.notifier.send(f"➕ Добавлена позиция (Δfloating {delta_float:+.2f})")
            if abs(delta_bal) > 1e-6 and abs(floating) > eps_money:
                sign = "+" if delta_bal >= 0 else "-"
                self.notifier.send(f"✂ Частичное закрытие ({sign}${abs(delta_bal):.2f}), всё ещё в рынке (floating {floating:+.2f})")
        self.last_balance, self.last_equity, self.last_floating = bal, eq, floating
