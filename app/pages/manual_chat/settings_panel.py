#!/usr/bin/env python3
"""
Ask Buddy's section of the shell's Settings window, as fields (see
core/settings_form.py). Kept as a mixin, apart from the web page, so
page.py is only the chat. The page provides self.settings, self.host,
_save(), and the hooks _on_writes_revoked(), _on_history_limit_changed()
and _reload_manual().

Only the fields the selected provider actually uses are shown, each
holding THAT provider's own stored value - switching provider never
overwrites another's model or key.

Test connection sends one tiny request that asks for a tool call (Ask Buddy
works through tools), on a thread, since a local model can take a while to
answer. The Model dropdown is the provider's own list (LLMClient.list_models),
fetched on a thread when the section is drawn with a key and address to ask
with, and again on Refresh; until then, or when it can't be fetched, the
model is typed.

Semantic search picks what embeds the manual's passages and the questions
(embedder.py). Set up downloads Buddy's own - llama.cpp and EmbeddingGemma,
each checked against its pinned checksum, llama.cpp scanned by Windows
Defender before it's used (local_llama.py) - after saying what it fetches,
from where, and EmbeddingGemma's licence. Its Test checks the vectors
against the manual's index, not just that something answers.
"""

from __future__ import annotations

import hashlib
import os
import sys
import time

from PySide6.QtCore import QCoreApplication, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog

from core import secrets_store
from core.safe_http import RequestStop
from core import settings_form as sf
from core.recycle import to_recycle_bin
from core.settings_dialog import refresh_open
from core.i18n import tr
from core.message_dialog import confirm
from core.write_consent import WriteConsentDialog

from . import embedder as emb
from . import local_llama
from .agent import DEFAULT_MAX_STEPS, MAX_MAX_STEPS
from .ask_folder import (
    ASK_BUDDY_DIR,
    MAX_INSTRUCTION_CHARS,
    ensure_folder,
    instructions_path,
    read_instructions,
    write_instructions,
)
from .bundle_builder import read_bundle_meta
from .bundle_dialog import ManualBuildDialog
from .config import (
    DEFAULT_HISTORY_TURNS,
    MAX_HISTORY_TURNS,
    PROVIDER_SPEC,
    default_data_paths,
    history_limit,
    llm_client_from_settings,
    manual_data_in,
    max_steps_limit,
    provider_spec,
    rebuild_target,
)
from .llm import AZURE_API_VERSION, PROVIDER_AZURE, PROVIDER_CODEX, PROVIDER_GEMINI, PROVIDER_OLLAMA, LLMError
from .retrieval import check_embedder

# How long a model list is trusted: the fields are redrawn on every change,
# and asking a server that isn't there can take a moment. A server on this
# PC or network gets a model pulled now and then; a cloud catalogue seldom
# changes, and Refresh asks again anyway.
MODEL_LIST_SECONDS = 20
CLOUD_LIST_SECONDS = 600
LOCAL_LIST_TIMEOUT = 2
CLOUD_LIST_TIMEOUT = 8


class _LLMJob(QThread):
    """Test connection, off the UI thread."""

    done = Signal(str, object)   # kind, result

    def __init__(self, kind, work):
        super().__init__()
        self.kind, self.work = kind, work
        self.request_stop = RequestStop()

    def run(self):
        try:
            with self.request_stop.watching():
                result = self.work()
        except LLMError as exc:
            result = exc
        except Exception as exc:  # noqa: BLE001 - shown to the user
            result = LLMError(f"{type(exc).__name__}: {exc}")
        self.done.emit(self.kind, result)


def _outliving(job):
    """A Settings job the application holds, not the page: the page can be
    deleted while it runs (a tool let go of, a test's page), and a QThread
    destroyed running takes Buddy down with it. Gone once it's finished; the
    page hears of it only while it's there."""
    job.setParent(QCoreApplication.instance())
    job.finished.connect(job.deleteLater)
    return job


class _ListModelsJob(QThread):
    """A provider's model list, off the UI thread - a server that isn't
    there, or a slow network, would otherwise freeze Settings while it's
    asked."""

    done = Signal(object, object, str)   # the list's cache key, models, error

    def __init__(self, key, work):
        super().__init__()
        self.key, self.work = key, work
        self.request_stop = RequestStop()

    def run(self):
        try:
            with self.request_stop.watching():
                models, error = self.work()
        except Exception as exc:  # noqa: BLE001 - shown under the field
            models, error = [], f"{type(exc).__name__}: {exc}"
        self.done.emit(self.key, models, error)


class _PinnedCheckJob(QThread):
    """local_llama.is_pinned_copy off the UI thread - hashing a model the
    first time takes a second or so, too long for Settings to wait on."""

    done = Signal()

    def __init__(self, path, item=None):
        super().__init__()
        self.path, self.item = path, item

    def run(self):
        local_llama.is_pinned_copy(self.path, self.item)
        self.done.emit()


class _EmbedJob(QThread):
    """Set up or Test for semantic search, off the UI thread: progress
    as it goes, then (ok, message)."""

    progressed = Signal(str)
    done = Signal(str, bool, str)       # kind, ok, message

    def __init__(self, kind, work):
        super().__init__()
        self.kind, self.work = kind, work
        self.cancel = False

    def run(self):
        try:
            ok, message = self.work(lambda text: self.progressed.emit(text), lambda: self.cancel)
        except local_llama.Cancelled:
            ok, message = False, "Set up was cancelled – nothing was kept."
        except local_llama.LlamaError as exc:
            ok, message = False, str(exc)
        except Exception as exc:  # noqa: BLE001 - shown to the user
            ok, message = False, f"{type(exc).__name__}: {exc}"
        self.done.emit(self.kind, ok, message)


def _set_up(want_runtime, want_model):
    """Set up's work: llama.cpp, then EmbeddingGemma, whichever is missing."""
    def work(say, cancelled):
        note = ""
        progress = lambda done, total, text: say(text)    # noqa: E731
        if want_runtime:
            _exe, note = local_llama.install_runtime(progress, cancelled)
        if want_model:
            model = local_llama.EMBEDDING_GEMMA
            local_llama.download(model, local_llama.ensure_models_dir() / model.name, progress, cancelled)
        done = "Semantic search is set up – Buddy's own EmbeddingGemma runs on this computer."
        return True, f"{done} {note}" if note else done
    return work


def _size_text(size):
    return f"{size / 1e9:.1f} GB" if size >= 1e9 else f"{max(1, round(size / 1e6))} MB"


class ChatSettingsMixin:
    # Where custom instructions live (ask_folder.py); tests point it elsewhere.
    ask_folder = ASK_BUDDY_DIR

    def manual_summary_text(self) -> str:
        bundle = self.settings.get("bundle_dir") or ""
        text = self.settings.get("text_path") or ""
        if not bundle and not text:
            bundle, text = default_data_paths()
        if not bundle and text:
            return f"The manual as plain text – keyword search only.\n{text}"
        if not bundle:
            return "No manual bundle yet – answers are not grounded in the manual."
        meta = read_bundle_meta(bundle)
        source = meta.get("source") or {}
        title = source.get("title") or "DaVinci Resolve Reference Manual"
        built = (meta.get("built_utc") or "")[:10] or "unknown date"
        kind = "semantic + keyword" if meta.get("vector") else "keyword only"
        chunks = meta.get("chunks")
        count = f"{chunks:,} passages, " if isinstance(chunks, int) else ""
        return f"{title} – {count}{kind}, built {built}.\n{bundle}"

    # ------------------------------------------------------ model lists --

    def _list_key(self, provider):
        """What a model list depends on: the provider, its address and key
        (a digest - a new key may see other models), Azure's version."""
        client = llm_client_from_settings(self.settings)
        key = hashlib.sha256(client.api_key.encode("utf-8")).hexdigest()[:16] if client.api_key else ""
        return provider, client.base_url, key, client.api_version if provider == PROVIDER_AZURE else ""

    def _model_list(self, provider):
        """(models, note, loading) for the Model dropdown: the list already
        fetched for this provider, address and key - asked for again off the
        UI thread once it's old - and why there's none, if there isn't."""
        client = llm_client_from_settings(self.settings)
        problem = client.list_problem()
        if problem:
            return [], problem, False           # no key or address yet: nothing to ask
        cache = self.__dict__.setdefault("_model_lists", {})
        key = self._list_key(provider)
        hit = cache.get(key)
        ttl = MODEL_LIST_SECONDS if client.local else CLOUD_LIST_SECONDS
        if not hit or time.monotonic() - hit[0] >= ttl:
            self._list_soon(key, self._list_work(client))
        loading = getattr(self, "_listing", None) == key
        return (hit[1], hit[2], loading) if hit else ([], "", loading)

    @staticmethod
    def _list_work(client):
        """What asks the provider for its models: (models, note)."""
        def work():
            try:
                models = client.list_models(timeout=LOCAL_LIST_TIMEOUT if client.local else CLOUD_LIST_TIMEOUT)
            except LLMError as exc:
                if not client.local or not str(exc).startswith("Couldn't reach"):
                    return [], str(exc)
                if client.provider == PROVIDER_OLLAMA:
                    return [], "Ollama isn't answering at that address – type a model name."
                return [], f"{client.label} isn't answering at {client.base_url} – is the server running?"
            return models, "" if models else "The server listed no chat models."
        return work

    def _list_soon(self, key, work):
        if getattr(self, "_list_job", None) is not None:
            return                  # one at a time - a changed address or key is asked once this one's back
        job = _outliving(_ListModelsJob(key, work))
        job.done.connect(self._on_models_listed)
        job.finished.connect(self._list_job_finished)
        self._list_job, self._listing = job, key
        job.start()

    def _on_models_listed(self, key, models, error):
        self.__dict__.setdefault("_model_lists", {})[key] = (time.monotonic(), models, error)
        self._listing = None
        refresh_open(self.tool_id)              # the Model dropdown, or why it's a typed field

    def _list_job_finished(self):
        self._list_job = self._listing = None

    def _refresh_models(self, ui):
        """Refresh: the list fetched again now, whatever its age - the one
        shown stays until the new one's back."""
        provider = self.settings.get("provider", PROVIDER_GEMINI)
        if provider not in PROVIDER_SPEC:
            provider = PROVIDER_GEMINI
        cache, key = self.__dict__.setdefault("_model_lists", {}), self._list_key(provider)
        if key in cache:
            cache[key] = (float("-inf"), *cache[key][1:])
        self._model_list(provider)
        ui.refresh()

    def _start_job(self, kind, work, ui):
        if getattr(self, "_llm_job", None) is not None:
            return ui.status("Still waiting for the last answer…", "")
        self._job_provider = self.settings.get("provider", PROVIDER_GEMINI)
        self._job_ui = ui
        self._llm_job = _outliving(_LLMJob(kind, work))
        self._llm_job.done.connect(self._llm_job_done)
        self._llm_job.finished.connect(self._llm_job_finished)
        self._llm_job.start()

    def _llm_job_finished(self):
        self._llm_job = self._ending_job = None

    def _llm_job_done(self, kind, result):
        """Back on the UI thread (a queued signal to a bound method). The
        job counts as done now, so the redraw below shows it; a reference
        is kept until its thread has really ended."""
        self._ending_job, self._llm_job = getattr(self, "_llm_job", None), None
        ui = getattr(self, "_job_ui", None)
        provider = self.settings.get("provider", PROVIDER_GEMINI)
        ok, message = (False, str(result)) if isinstance(result, LLMError) else result
        tone = "success" if ok else "danger"
        if kind == "codex_login" and ok:
            self.__dict__.get("_model_lists", {}).pop((PROVIDER_CODEX, "", "", ""), None)
        if self._job_provider != provider:
            refresh_open(self.tool_id)
            return
        self._test_result = (provider, message, tone)
        if ui is not None:
            try:
                ui.status(message, tone)
                ui.refresh()
            except RuntimeError:
                pass   # the Settings window was closed meanwhile

    # ---------------------------------------------------------- fields --

    def _chat_fields(self):
        provider = self.settings.get("provider", PROVIDER_GEMINI)
        if provider not in PROVIDER_SPEC:
            provider = PROVIDER_GEMINI
        spec = provider_spec(self.settings, provider)
        listed, list_note, loading = self._model_list(provider)
        test = getattr(self, "_test_result", None)
        test = test if test and test[0] == provider else None
        busy = getattr(self, "_llm_job", None) is not None
        buttons = [("Testing…" if busy else "Test connection", "test_connection")]
        if provider == PROVIDER_CODEX and not busy:
            buttons.insert(0, ("Sign in with ChatGPT", "codex_login"))
        history, steps = history_limit(self.settings), max_steps_limit(self.settings)
        return [
            sf.heading("AI provider"),
            sf.select("provider", "Provider", provider, [(pid, s["label"]) for pid, s in PROVIDER_SPEC.items()]),
            # Saved when it's left, not per keystroke: each change of address
            # asks the server there for its models.
            sf.text("base_url", spec.get("base_label", "Base URL"), self.settings.get(spec["base_url_key"], ""),
                    placeholder=spec.get("base_placeholder", "")) if spec["base_url_key"] else None,
            # The provider's own list once it's fetched; a typed field, with
            # why, when it can't be (no key yet, the server isn't running).
            sf.combo("model", spec.get("model_label", "Model"), self.settings.get(spec["model_key"], ""),
                     listed, loading=loading, refresh="refresh_models", placeholder=spec["model_placeholder"],
                     suggest=spec.get("models"), hint_text=list_note or None),
            sf.text("api_key", spec.get("key_label", "API key"), secrets_store.unlock(self.settings.get(spec["api_key_key"], "")),
                    placeholder="Paste your API key", password=True, live=True) if spec["api_key_key"] else None,
            sf.text("api_version", "API version", self.settings.get(spec["api_version_key"], ""),
                    placeholder=AZURE_API_VERSION) if spec.get("api_version_key") else None,
            sf.hint(spec["note"]) if provider == PROVIDER_CODEX else sf.hint("", html=spec["note"]),   # Buddy's own text, with links
            sf.buttons(*buttons),
            sf.hint(test[1], tone=test[2]) if test else None,
            sf.slider("history_turns", "Conversation memory", history, 0, MAX_HISTORY_TURNS, DEFAULT_HISTORY_TURNS,
                      {n: "Off" if not n else "1 turn" if n == 1 else f"{n} turns" for n in range(MAX_HISTORY_TURNS + 1)},
                      hint_text="Past question/answer pairs replayed to the model each request; older ones "
                                "are kept as a short summary. 0 means every question is standalone."),
            sf.slider("max_steps", "Tool call budget", steps, DEFAULT_MAX_STEPS, MAX_MAX_STEPS, DEFAULT_MAX_STEPS,
                      {n: "1 call" if n == 1 else f"{n} calls" for n in range(DEFAULT_MAX_STEPS, MAX_MAX_STEPS + 1)},
                      hint_text="How many tool calls Buddy may make per answer before it gives up – manual "
                                "searches, reading your project, offering tools. More calls let it dig deeper on "
                                "hard questions, but each one is an extra model round-trip that uses more tokens."),
            sf.check("stream_answers", "Show answers as they're written", bool(self.settings.get("stream_answers", True)),
                     hint_text="The answer appears word by word instead of all at once. A server that can't "
                               "do this is asked the ordinary way."),
            sf.check("suggest_followups", "Suggest follow-up questions",
                     bool(self.settings.get("suggest_followups", True)),
                     hint_text="Up to three questions under each answer that you can ask with a click."),
            sf.heading("Project changes"),
            sf.check("allow_project_reads", "Let Ask Buddy send my project's details to my AI provider",
                     self.project_reads_allowed(),
                     hint_text="Ask Buddy reads your project's settings, timeline, clip and marker names to answer "
                               "questions about it, and a cloud provider receives what it reads. Off, it answers "
                               "from the manual only. A server on your own PC or network needs no permission.")
            if not llm_client_from_settings(self.settings).local else None,
            sf.check("allow_project_writes", "Allow Buddy to make changes to my project",
                     self.settings.get("allow_project_writes", False),
                     hint_text="Off by default. Turning it on asks you to type a sentence confirming you understand "
                               "the risk, every time – unticking this box revokes consent, and re-ticking it asks "
                               "again. Buddy always shows you exactly what it wants to change and waits for you to "
                               "press Apply."),
        ]

    def settings_fields(self):
        return [*self._chat_fields(), *self._instruction_fields(), *self._semantic_fields(), *self._manual_fields()]

    def _manual_fields(self):
        return [
            sf.heading("Manual data"),
            sf.hint(self.manual_summary_text()),
            sf.buttons(*self._manual_buttons()),
        ]

    def _manual_folder(self) -> str:
        """The folder the manual's data is read from now, or ""."""
        bundle = self.settings.get("bundle_dir") or ""
        text = self.settings.get("text_path") or ""
        if not bundle and not text:
            bundle, text = default_data_paths()
        folder = bundle or (os.path.dirname(text) if text else "")
        return folder if folder and os.path.isdir(folder) else ""

    def _manual_buttons(self):
        """Choose folder… points Ask Buddy at manual data kept somewhere
        else (a shared drive, another install's); Use Buddy's own goes
        back to the one Buddy finds by itself."""
        buttons = [("Choose folder…", "choose_manual")]
        if self._manual_folder():
            buttons.append(("Open folder", "open_manual_folder"))
        if self.settings.get("bundle_dir") or self.settings.get("text_path"):
            buttons.append(("Use Buddy's own", "reset_manual"))
        return [*buttons, ("Rebuild from PDF…", "rebuild_manual")]

    def _set_manual(self, bundle, text, ui, message):
        self._save("bundle_dir", bundle)
        self._save("text_path", text)
        self._reload_manual()               # the next question searches it
        ui.status(message, "success")
        ui.refresh()

    def settings_pages(self):
        """Settings' AI group has the chat model and the manual search;
        Tools > Ask Buddy points there."""
        return [
            sf.page("ai_chat", "ai", "Chat assistant", [*self._chat_fields(), *self._instruction_fields()],
                    "The model Ask Buddy answers with – and Subtitles' AI translation."),
            sf.page("ai_search", "ai", "Manual search", [*self._semantic_fields(), *self._manual_fields()],
                    "How Ask Buddy finds the right pages of the manual for a question."),
            sf.page(self.tool_id, "tools", self.display_name, [
                sf.hint("Ask Buddy's settings are with the rest of Buddy's AI."),
                sf.link("Chat assistant", "ai_chat", "The provider and model, memory, custom instructions and "
                                                     "project changes."),
                sf.link("Manual search", "ai_search", "Semantic search and the manual's data."),
            ]),
        ]

    # ------------------------------------------------ the Model library --

    def project_reads_allowed(self, llm=None) -> bool:
        """What Ask Buddy reads of the open project (names, clips, markers,
        settings) goes to the AI provider with the question. A server on this
        PC or the user's network needs no leave; a cloud one needs theirs, for
        that address."""
        llm = llm or llm_client_from_settings(self.settings)
        return llm.local or self.settings.get("project_read_consent") == llm.destination

    def ai_models(self):
        """The chat model, the embedding models on disk (or the one to get)
        and llama.cpp - rows for Settings' Model library."""
        client = llm_client_from_settings(self.settings)
        problem = client.validate()
        if problem:
            chat_chip, where = {"text": "Not set up", "tone": "warn", "tip": problem}, "missing"
        elif client.local:
            chat_chip, where = {"text": "Your server", "tone": "ok", "tip": client.base_url}, "local"
        else:
            chat_chip, where = {"text": "Cloud", "tone": "cloud", "tip": f"Sends your questions to {client.label}."}, "cloud"
        rows = [{
            "id": "chat", "label": client.model or client.label, "raw": True, "kind": "Chat",
            "sub": ["Chat", "Ask Buddy", "Subtitles' AI translation", client.label],
            "chip": chat_chip, "where": where, "actions": [{"label": "Change", "page": "ai_chat"}],
        }]
        backend = self.settings.get("embed_backend") or emb.BACKEND_AUTO
        chosen = emb.chosen_model_file(self.settings)
        busy = getattr(self, "_embed_job", None) is not None
        files = local_llama.model_files()
        # Buddy's own downloads, by file name: (the download, its name, the tools that use it).
        media_tools = ["Asset Manager", "Footage Search"]
        own = {local_llama.EMBEDDING_GEMMA.name: (local_llama.EMBEDDING_GEMMA, "EmbeddingGemma", ["Ask Buddy"]),
               local_llama.EMBEDDING_GEMMA_2.name: (local_llama.EMBEDDING_GEMMA_2, "EmbeddingGemma 2", media_tools),
               local_llama.EMBEDDING_GEMMA_2_MEDIA.name: (local_llama.EMBEDDING_GEMMA_2_MEDIA,
                                                          "EmbeddingGemma 2 – pictures and sound", media_tools)}
        # llama.cpp loads the picture-and-sound half beside its model: not a model to pick, but a file to show.
        media_half = local_llama.MODELS_DIR / local_llama.EMBEDDING_GEMMA_2_MEDIA.name
        for path in [*files, *([media_half] if local_llama.is_gguf(media_half) else [])]:
            item, label, tools = own.get(path.name, (None, path.name, ["Ask Buddy"]))
            pinned = item is not None
            verified = pinned and local_llama.pinned_copy_known(path, item)
            if verified is None:                # not checked yet: checked off the UI thread, then shown
                self._check_pinned(path, item)
            in_use = backend in (emb.BACKEND_AUTO, emb.BACKEND_BUDDY) and chosen == path
            try:
                size = path.stat().st_size
            except OSError:
                size = 0
            rows.append({
                "id": f"gguf:{path.name}", "label": label, "raw": True,
                "kind": "Search", "sub": ["Search", *tools, *(["in use"] if in_use else [])],
                "size": _size_text(size), "bytes": size, "where": "local", "note": str(path),
                "chip": ({"text": "Verified", "tone": "ok", "tip": "Exactly the file Buddy downloads, checksum and all."}
                         if verified else
                         {"text": "Checking…", "tone": "", "tip": "Comparing it with the file Buddy downloads."}
                         if verified is None else
                         {"text": "Not verified", "tone": "warn",
                          "tip": "Not the file Buddy downloads – a GGUF holds no code, but use ones from sources you trust."}),
                "actions": [{"label": "Remove", "action": f"embed_remove:{path.name}", "disabled": busy,
                             "tip": "Moves the file to the Trash." if sys.platform == "darwin"
                                    else "Moves the file to the Recycle Bin."}],
            })
        if not any(p.name == local_llama.EMBEDDING_GEMMA.name for p in files):
            rows.append({
                "id": "gguf:embeddinggemma", "label": "EmbeddingGemma", "raw": True, "kind": "Search",
                "sub": ["Search", "Ask Buddy"],
                "size": f"{local_llama.EMBEDDING_GEMMA.mb} MB", "where": "missing",
                "chip": {"text": "Not downloaded", "tone": ""},
                "actions": [{"label": "Setting up…" if busy else "Set up", "action": "embed_setup", "disabled": busy}],
            })
        runtime = local_llama.server_exe()
        build = local_llama.runtime_download()
        if runtime is not None or build is not None:
            # An earlier Buddy's release keeps running until a Set up fetches this one's.
            folder = local_llama.runtime_dir() or local_llama.RUNTIME_DIR
            size = local_llama.folder_size(folder) if runtime else 0
            rows.append({
                "id": "llama.cpp", "label": "llama.cpp", "raw": True, "kind": "Engine",
                "sub": ["Engine", "runs Buddy's search models", f"release {folder.name if runtime else local_llama.RELEASE}"],
                "size": _size_text(size) if runtime else f"{build.mb} MB", "bytes": size,
                "where": "local" if runtime else "missing", "note": str(folder) if runtime else "",
                "chip": ({"text": "Installed", "tone": "ok",
                          "tip": "Checked against its published checksum when it was downloaded."
                                 if sys.platform == "darwin" else
                                 "Checked against its published checksum and scanned by Windows Defender when it was "
                                 "downloaded."} if runtime else {"text": "Not downloaded", "tone": ""}),
                "actions": [] if runtime else [{"label": "Set up", "action": "embed_setup", "disabled": busy}],
            })
        return rows

    def _check_pinned(self, path, item=None):
        if getattr(self, "_pinned_job", None) is not None:
            return
        job = _outliving(_PinnedCheckJob(path, item))
        job.done.connect(self._on_pinned_checked)
        job.finished.connect(self._pinned_job_finished)
        self._pinned_job = job
        job.start()

    def _on_pinned_checked(self):
        refresh_open(self.tool_id)              # the Model library's chip: Verified or Not verified

    def _pinned_job_finished(self):
        self._pinned_job = None

    def ai_jobs(self):
        """Where Ask Buddy's questions go, for Settings' Privacy page."""
        client = llm_client_from_settings(self.settings)
        if client.validate():
            chat = {"where": "off", "text": "Not set up"}
        elif client.local:
            chat = {"where": "local", "text": "On this PC or your network"}
        else:
            chat = {"where": "cloud", "text": f"Sends to {client.label}"}
        embedder = emb.from_settings(self.settings)
        if embedder is None:
            search = {"where": "off", "text": "Keyword search only"}
        elif embedder.leaves_machine:
            search = {"where": "cloud", "text": "Sends to another server"}
        else:
            search = {"where": "local", "text": "On this PC"}
        writes = bool(self.settings.get("allow_project_writes", False))
        return [
            dict(chat, label="Chat assistant", page="ai_chat",
                 detail="Your questions, the manual passages found for them, your custom instructions and – when it "
                        "looks – details of your open project."),
            dict(search, label="Manual search", page="ai_search",
                 detail="Each question, to find the manual's passages for it."),
            {"label": "Changes to your project", "page": "ai_chat",
             "text": "Allowed" if writes else "Off", "tone": "warn" if writes else "ok",
             "detail": "Buddy shows exactly what it wants to change and waits for you to press Apply."
                       if writes else "Ask Buddy reads your project but never changes it."},
        ]

    # ------------------------------------------------- semantic search --

    def _semantic_fields(self):
        backend = self.settings.get("embed_backend") or emb.BACKEND_AUTO
        job = getattr(self, "_embed_job", None)
        result = getattr(self, "_embed_result", None)
        fields = [
            sf.heading("Semantic search"),
            sf.select("embed_backend", "Embedding model", backend, emb.BACKENDS),
        ]
        if backend in (emb.BACKEND_AUTO, emb.BACKEND_BUDDY):
            fields += self._buddy_embed_fields(backend, job)
        elif backend == emb.BACKEND_OLLAMA:
            fields.append(sf.hint("Ollama on this PC, with embeddinggemma pulled (ollama pull embeddinggemma)."))
        elif backend == emb.BACKEND_SERVER:
            server = emb.ServerEmbedder(self.settings.get("embed_base_url") or "",
                                        self.settings.get("embed_model") or "")
            fields += [
                sf.text("embed_base_url", "Server address", self.settings.get("embed_base_url") or "",
                        placeholder="LM Studio on this PC (127.0.0.1:1234)"),
                sf.text("embed_model", "Model", self.settings.get("embed_model") or "",
                        placeholder="its name there, e.g. text-embedding-embeddinggemma-300m"),
                sf.text("embed_api_key", "API key (optional)", secrets_store.unlock(self.settings.get("embed_api_key") or ""),
                        placeholder="only if the server asks for one", password=True),
                sf.hint("LM Studio, a llama-server started with --embedding, or any other OpenAI-compatible "
                        "/embeddings endpoint. It needs to run EmbeddingGemma to match the manual's index."),
                sf.hint("That address isn't on this computer or your local network – your questions are sent "
                        "there to be searched.", tone="danger") if server.leaves_machine else None,
            ]
        else:
            fields.append(sf.hint("Ask Buddy searches the manual by keywords only."))
        if backend != emb.BACKEND_OFF:
            fields.append(sf.buttons(("Testing…" if job and job.kind == "test" else "Test semantic search", "embed_test")))
        if result:
            fields.append(sf.hint(result[1], tone="success" if result[0] else "danger"))
        return [f for f in fields if f]

    def _buddy_embed_fields(self, backend, job):
        runtime, model = local_llama.server_exe(), emb.chosen_model_file(self.settings)
        files = local_llama.model_files()
        fields = []
        if backend == emb.BACKEND_AUTO:
            fields.append(sf.hint("Buddy's own model once it's set up, Ollama until then."))
        if runtime is None or model is None:
            build = local_llama.runtime_download()
            size = (0 if runtime or build is None else build.mb) + (0 if model else local_llama.EMBEDDING_GEMMA.mb)
            label = "Setting up…" if job and job.kind == "setup" else f"Set up – downloads {size} MB"
            fields += [
                sf.hint("Set up downloads llama.cpp, which runs models on this computer, and EmbeddingGemma, the "
                        "model the manual's index is built with – no other app needed."),
                sf.buttons((label, "embed_setup")),
            ]
        if files:
            names = [(f.name, f.name) for f in files]
            fields.append(sf.select("embed_model_file", "Model file", model.name if model else files[0].name,
                                    names, raw=True))
        fields += [
            sf.info("Models folder", str(local_llama.MODELS_DIR), raw=True),
            sf.buttons(("Open folder", "embed_open_folder")),
            sf.link("Change the models folder", "ai_library",
                    "Keep them somewhere else – a folder LM Studio or another app shares, say."),
            sf.hint("To use another embedding model, drop its GGUF file in this folder. Only GGUF files are run – "
                    "they hold no code. Use ones from sources you trust. A model other than EmbeddingGemma needs "
                    "Rebuild from PDF… so the manual's index matches it."),
        ]
        return fields

    def _start_embed_job(self, kind, work, ui):
        if getattr(self, "_embed_job", None) is not None:
            return ui.status("Still busy with the last one…", "")
        self._embed_ui = ui
        self._embed_result = None
        self._embed_job = _EmbedJob(kind, work)
        self._embed_job.progressed.connect(self._embed_progress)
        self._embed_job.done.connect(self._embed_done)
        self._embed_job.start()
        try:
            ui.refresh()
        except RuntimeError:
            pass

    def _embed_progress(self, text):
        ui = getattr(self, "_embed_ui", None)
        try:
            if ui is not None:
                ui.status(text, "")
        except RuntimeError:
            pass

    def _embed_done(self, kind, ok, message):
        job, self._embed_job = self._embed_job, None
        self._ending_embed_job = job                    # kept until its thread has ended
        self._embed_result = (ok, message)
        if kind == "setup" and ok:
            model = emb.chosen_model_file(self.settings)
            if model is not None:
                self._save("embed_model_file", model.name)
            self._reload_manual()
        ui = getattr(self, "_embed_ui", None)
        try:
            if ui is not None:
                ui.status(message, "success" if ok else "danger")
                ui.refresh()
        except RuntimeError:
            pass                        # the Settings window was closed meanwhile

    def _confirm_setup(self, ui, want_runtime, want_model) -> bool:
        """What Set up downloads, from where, under what licence - before
        anything is fetched."""
        # Each part translated on its own: the dialog can't match them joined.
        parts = [tr("Buddy will download:")]
        if want_runtime:
            item = local_llama.runtime_download()
            scanned = ", and scanned by Windows Defender before it's used." if os.name == "nt" else "."
            parts.append(tr(f"• llama.cpp, {item.mb} MB – runs the model on this computer. MIT licence, from the "
                            "llama.cpp project's GitHub releases (github.com/ggml-org/llama.cpp). Checked against its "
                            f"published checksum{scanned}"))
        if want_model:
            parts.append(tr(f"• EmbeddingGemma, {local_llama.EMBEDDING_GEMMA.mb} MB – Google's embedding model, from "
                            "huggingface.co/ggml-org, checked against its published checksum. It's under the Gemma "
                            "Terms of Use (ai.google.dev/gemma/terms) – downloading it means you accept them."))
        parts.append(tr(f"It all goes in {local_llama.ROOT}. Nothing else is installed, and the model only ever runs "
                        "on this computer."))
        return confirm(ui.parent, "Set up semantic search", "\n\n".join(parts), ok="Download and set up")

    def _instruction_fields(self):
        """Custom instructions: the text box edits ask_folder's file, so
        what's shown is always what's on disk - an edit made in a text
        editor shows up the next time Settings draws."""
        text = read_instructions(self.ask_folder)
        size = len(text.strip())
        too_long = None
        if size > MAX_INSTRUCTION_CHARS:
            too_long = (f"Only the first {MAX_INSTRUCTION_CHARS:,} characters are sent with each question; "
                        f"these instructions have {size:,}.")
        return [
            sf.heading("Custom instructions"),
            sf.textarea("instructions", "What Ask Buddy should know about you and your work", text,
                        placeholder="For example:\n- We deliver 4K DCI at 24 fps, ProRes 422 HQ, Rec.709 Gamma 2.4.\n"
                                    "- Clips are named SHOW_EP_SCENE_TAKE.\n- Keep answers short, steps as a list.",
                        hint_text="Sent with every question – your delivery specs, naming conventions, how you like "
                                  "answers. Buddy still cites the manual for how Resolve works, and still asks "
                                  "before changing your project.",
                        error=too_long),
            sf.info("Saved in", instructions_path(self.ask_folder), raw=True),
            sf.buttons(("Open folder", "open_ask_folder")),
        ]

    def on_setting(self, key, value, ui):
        if key in ("api_key", "embed_api_key"):
            try:
                value = secrets_store.lock(str(value or "").strip())
            except OSError:
                ui.status("Couldn't protect the API key. The saved key hasn't changed.", "danger")
                return
        if key == "instructions":
            try:
                write_instructions(str(value or ""), self.ask_folder)
            except OSError as exc:
                ui.status(f"Couldn't save the instructions: {exc}", "danger")
            else:
                ui.status("Custom instructions saved.", "success")
            return
        if key in ("embed_backend", "embed_model_file", "embed_base_url", "embed_model", "embed_api_key"):
            value = str(value or "").strip()
            if key == "embed_backend" and value not in dict(emb.BACKENDS):
                return
            self._save(key, value)
            self._embed_result = None
            self._reload_manual()           # the next question searches with it
            return
        spec = provider_spec(self.settings)
        if key in ("provider", "model", "api_key", "base_url", "api_version"):
            self._test_result = None   # a test of something else
        if key == "provider":
            if value in PROVIDER_SPEC:
                self._save("provider", value)
        elif key == "model":
            self._save(spec["model_key"], str(value or "").strip())
        elif key == "api_key" and spec["api_key_key"]:
            self._save(spec["api_key_key"], value)
        elif key == "base_url" and spec["base_url_key"]:
            self._save(spec["base_url_key"], str(value or "").strip())
        elif key == "api_version" and spec.get("api_version_key"):
            self._save(spec["api_version_key"], str(value or "").strip())
        elif key == "history_turns" and isinstance(value, int) and 0 <= value <= MAX_HISTORY_TURNS:
            self._save("history_turns", value)
            # Now rather than at the next answer, so lowering the limit
            # mid-conversation does what the user just asked for.
            self._on_history_limit_changed()
        elif key == "max_steps" and isinstance(value, int) and DEFAULT_MAX_STEPS <= value <= MAX_MAX_STEPS:
            self._save("max_steps", value)
        elif key in ("stream_answers", "suggest_followups"):
            self._save(key, bool(value))
        elif key == "allow_project_reads":
            self._save("project_read_consent", llm_client_from_settings(self.settings).destination if value else "")
            self._read_declined = None
        elif key == "allow_project_writes":
            self._on_writes_toggled(bool(value), ui)

    def models_busy(self):
        return "Ask Buddy is still busy with the last one…" if getattr(self, "_embed_job", None) is not None else ""

    def models_moving(self):
        local_llama.stop_all()                  # a running server holds its model file open

    def models_moved(self):
        refresh_open(self.tool_id)

    def on_settings_action(self, action, ui):
        if action == "codex_login" and self.settings.get("provider") == PROVIDER_CODEX:
            from .codex import sign_in
            ui.status("Sign in with ChatGPT", "")
            self._start_job("codex_login", sign_in, ui)
        elif action == "test_connection":
            client = llm_client_from_settings(self.settings)
            ui.status(f"Asking {client.label}…", "")
            self._start_job("test", client.test, ui)
        elif action == "refresh_models":
            self._refresh_models(ui)
        elif action == "open_ask_folder":
            try:
                folder = ensure_folder(self.ask_folder)
            except OSError as exc:
                return ui.status(f"Couldn't create the folder: {exc}", "danger")
            QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
        elif action == "embed_setup":
            want_runtime = local_llama.server_exe() is None
            want_model = emb.chosen_model_file(self.settings) is None
            if want_runtime and local_llama.runtime_download() is None:
                return ui.status("There's no llama.cpp build for this computer – use Ollama or another server.",
                                 "danger")
            if (want_runtime or want_model) and self._confirm_setup(ui, want_runtime, want_model):
                self._start_embed_job("setup", _set_up(want_runtime, want_model), ui)
        elif action.startswith("embed_remove:"):
            self._remove_model_file(action.split(":", 1)[1], ui)
        elif action == "embed_open_folder":
            try:
                folder = local_llama.ensure_models_dir()
            except OSError as exc:
                return ui.status(f"Couldn't create the folder: {exc}", "danger")
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        elif action == "embed_test":
            embedder = emb.from_settings(self.settings)
            bundle = self.settings.get("bundle_dir") or default_data_paths()[0]
            if embedder is None:
                return ui.status("Semantic search is off.", "")
            ui.status(f"Asking {embedder.label}…", "")
            self._start_embed_job("test", lambda _say, _cancelled: check_embedder(bundle, embedder), ui)
        elif action == "choose_manual":
            folder = QFileDialog.getExistingDirectory(
                ui.parent, tr("Choose the folder with the manual's data (it contains chunks.jsonl)"),
                self._manual_folder())
            if not folder:
                return
            bundle, text = manual_data_in(folder)
            if not bundle and not text:
                return ui.status("That folder has no manual data – it should contain chunks.jsonl (or a "
                                 "manual.txt). Rebuild from PDF… makes it from the manual's PDF.", "danger")
            self._set_manual(bundle, text, ui, "Ask Buddy now reads the manual from that folder.")
        elif action == "open_manual_folder":
            folder = self._manual_folder()
            if folder:
                QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
        elif action == "reset_manual":
            self._set_manual("", "", ui, "Ask Buddy reads its own copy of the manual again.")
        elif action == "rebuild_manual":
            # Over the Settings window: it's modal, so the build window stacks on it.
            dialog = ManualBuildDialog(ui.parent, rebuild_target(self.settings), emb.from_settings(self.settings))
            dialog.built.connect(self._reload_manual)
            dialog.exec()

    def _remove_model_file(self, name, ui):
        media = [local_llama.MODELS_DIR / item.name for item in local_llama.MEDIA_SEARCH_FILES]
        path = next((p for p in [*local_llama.model_files(), *media] if p.name == name and p.is_file()), None)
        if path is None:
            return
        if path in media:
            text = tr(f"{name} goes to the Trash. Asset Manager's and Footage Search's search by description need "
                      "it – their Set up downloads it again."
                      if sys.platform == "darwin" else
                      f"{name} goes to the Recycle Bin. Asset Manager's and Footage Search's search by description "
                      "need it – their Set up downloads it again.")
        else:
            text = tr(f"{name} goes to the Trash. Semantic search needs an "
                      "embedding model – Set up downloads EmbeddingGemma again."
                      if sys.platform == "darwin" else
                      f"{name} goes to the Recycle Bin. Semantic search needs an "
                      "embedding model – Set up downloads EmbeddingGemma again.")
        if not ui.confirm("Remove the model?", text, ok="Remove", danger=True):
            return
        local_llama.stop_all()                  # a running server holds the file open
        try:
            to_recycle_bin([str(path)])
        except OSError as exc:
            return ui.status(f"Couldn't remove {name}: {exc}", "danger")
        if self.settings.get("embed_model_file") == name:
            self._save("embed_model_file", "")
        self._reload_manual()
        ui.status(f"{name} moved to the Trash." if sys.platform == "darwin"
                  else f"{name} moved to the Recycle Bin.", "success")

    def _on_writes_toggled(self, checked, ui):
        """Ticking asks for consent; unticking revokes it immediately.

        Consent is never cached: there is no "already agreed" state, so
        every transition from off to on goes through the window again.
        Revoking needs no confirmation - making it harder to turn OFF a
        dangerous capability would be exactly backwards."""
        if not checked:
            self._save("allow_project_writes", False)
            self._on_writes_revoked()
            return
        self._save("allow_project_writes", bool(WriteConsentDialog.obtain(ui.parent)))
