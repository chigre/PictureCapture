from types import SimpleNamespace

from picture_capture.ui import review_wheel_bindings as owner


def test_disposable_widgets_receive_the_same_scripts_not_new_callback_commands(monkeypatch):
    class FakeHost:
        def __init__(self):
            self.bindings = {}
            self.registered = []
        def bind(self, sequence, callback=None):
            if callback is None:
                assert callable(self.bindings[sequence])
                return f"generated Tk binding {sequence}"
            self.bindings[sequence] = callback
            if callable(callback):
                self.registered.append(sequence)

    monkeypatch.setattr(owner, "Misc", FakeHost)
    events = []
    review = SimpleNamespace(
        scroll_rows=lambda event: events.append(event),
        scroll_rows_linux=events.append,
    )
    host, first, second = FakeHost(), FakeHost(), FakeHost()
    owner.initialize_review_wheel_host(review, host)
    owner.bind_review_wheel_widgets(review, first, stable_host=host)
    owner.bind_review_wheel_widgets(review, second, stable_host=host)
    assert host.registered == ["<MouseWheel>", "<Button-4>", "<Button-5>"]
    assert first.bindings == second.bindings == dict(host._pc_review_wheel_scripts)
    assert first.registered == second.registered == []
    for sequence in host.registered:
        host.bindings[sequence]("event")
    assert events == ["event", -1, 1]


def test_real_tk_wheel_dispatch_preserves_break_and_host_lifetime():
    import tkinter as tk
    import pytest

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")

    events = []
    def wheel(event):
        events.append((event.widget, event.delta))
        return "break"

    review = SimpleNamespace(scroll_rows=wheel, scroll_rows_linux=events.append)
    try:
        host = tk.Frame(root)
        host.pack()
        owner.initialize_review_wheel_host(review, host)
        root.bind("<MouseWheel>", lambda _event: events.append("propagated"))
        for _ in range(3):
            child = tk.Entry(host)
            child.pack()
            owner.bind_review_wheel_widgets(review, child, stable_host=host)
            root.update()
            child.event_generate("<MouseWheel>", delta=120)
            root.update()
            assert events.pop() == (child, 120)
            assert events == []
            child.destroy()
        script = host._pc_review_wheel_scripts[0][1]
        command = script.split("[", 1)[1].split()[0]
        assert root.tk.call("info", "commands", command)
        host.destroy()
        assert not root.tk.call("info", "commands", command)
    finally:
        root.destroy()
