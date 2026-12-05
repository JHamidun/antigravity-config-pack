> Запуск генерации в Runway через браузер (`unlimited_ui`). Источник: Codex-пакет от 13.10.2026; наблюдения сделаны оператором Codex в пилотной сессии 13.10.2026 и автором документа не воспроизводились — перепроверять на живом UI (селекторы и поведение меняются). Текст ниже — оригинал без правок.
> Как читать в Claude Code: `browser_evaluate`/`browser_snapshot` у нас разрешены, чтобы ПРОЧИТАТЬ состояние (атрибуты кнопки, значение промпта, слоты) и вставить текст; нельзя использовать их, чтобы обойти блокировку, лимит ёмкости или отключённую кнопку. Наш общий браузерный фолбэк — `runway-seedance.md` §8; здесь — гейт перед единственным кликом.

# Runway UI submission: readiness is not acceptance

This is an execution checklist for the observed Runway web route, not a change to
the production contract and not permission to call undocumented browser APIs.
Use only the browser tool's currently documented UI/DOM inspection methods.

## Read the real button state before every click

An observed Unlimited generation left the Generate button with `disabled=false`
but `data-soft-disabled="true"`. The accessibility tree did not label it disabled.
A click in that state did not produce a new task/card. Therefore an enabled-looking
button or a successful click command is not a dispatch gate.

Before each submission, re-read the actual Generate element. Require no native
`disabled`, no `aria-disabled="true"`, and no `data-soft-disabled="true"`. When a
supported tool cannot inspect those attributes, do not infer readiness from the
accessibility tree alone. Wait for a directly observable ready state or report the
inspection limit. Never remove/override disabled attributes or bypass capacity.

Do not fill a prompt/change references or settings and immediately click Generate.
Allow the app to commit the change, then obtain a fresh canonical readback of:

- selected model, duration and aspect;
- actual Unlimited/Credits selection;
- all reference slots in order and their filenames;
- the complete prompt, matching the compiled request without truncated text;
- Generate readiness, including its soft-disabled attribute when exposed.

## Input controls and committed state

In the observed session, accessibility `setValue` sometimes did not persist the
React prompt, while a normal select-all/paste interaction did. A reported fill
success is not enough: blur/focus as needed through supported UI actions and read
the committed prompt again. Never switch to page runtime evaluation or another
undocumented control channel to defeat a timeout or tool restriction.

For file inputs, use the tool's supported upload/UI path. The session recovered
an upload interaction using an accessibility click after a DOM operation timed
out; this is a local observation, not a guarantee for every browser version.
Recheck uploaded slots before clicking Generate.

## One click, then reconcile

Save a local request hash, UTC, settings/slots, readiness readback and before/after
evidence. Click once. Confirm a new matching card/task and reconcile its actual
task ID, prompt and model. Do not equate a click return, an unchanged gallery,
a spinner or another task's percentage with acceptance of this request.

If acceptance is ambiguous, record/retain unknown and reconcile account history.
Do not automatically click again, switch to Credits, alter the frozen request or
manufacture a task ID. A reconciled ignored click belongs in evidence; any later
submission still needs an explicit dispatch decision under the current contract.

Downloading a completed task may be recorded directly from its real task evidence
and verified local MP4; a fabricated earlier submitted event is not necessary.
Generation success remains unreviewed output, never voice, lip-sync or final QA.

## Evidence boundary

The soft-disabled and input-control findings above were observed by the production
operator during the 2026-10-13 pilot session. They were not independently reproduced
by the documentation writer. Re-observe the live UI; selectors and behavior can
change. No provider request, synthetic receipt or contract bypass is prescribed.
