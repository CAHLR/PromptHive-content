# PromptHive logging

What PromptHive saves, where it goes, and what each field means.

## Where logs live

All logs are in the Firestore database of the Firebase project **oatutor-askoski**:

```
PromptHive/{env}/{collection}/{documentId}
```

- `env` is `dev` for tests and `prod` for real use. It comes from `PROMPTHIVE_FIRESTORE_ENV` (default `dev`).
- On AWS, logging is on when `PROMPTHIVE_EVENT_LOGGING=firestore` (the default in `aws/api/template.yaml`). If it is `off`, or no Firebase key is set, PromptHive still works but saves nothing.
- Logs are never deleted or edited by PromptHive, except the shared prompt fields listed under [Shared prompt history](#shared-prompt-history).

## What saves what

| Action | Collection | Code |
|---|---|---|
| Generate Questions | `questionGenerations` | `services/event_logger.py` → `log_question_generation` |
| Generate Questions with the difficulty filter on | `questionGenerations` and `difficultyEstimates` (`source: after_generation`) | same, plus `log_difficulty_estimation` |
| Estimate Difficulty | `difficultyEstimates` (`source: estimate_button`) | `log_difficulty_estimation` |
| Generate Hints | `hintGenerations` | `log_hint_generation` |
| Running any prompt in the Prompt Scratch Pad | `scratchpadPromptHints` | `services/prompt_library_firestore.py` → `commit_scratchpad_prompt_hint` |
| Save (adds a prompt to the Shared Prompt Library) | `promptHints` | `commit_prompt_hint` |
| Like or unlike a shared prompt | updates `likedUsers` on the `promptHints` document | `toggle_like_prompt_hint` |
| Mark a prompt as tested on another lesson | updates `lessonsTested` on the `promptHints` document | `update_lessons_tested_on_prompt_hint` |

On AWS, `serverless_api.py` calls these through `services/cloud_events.py` → `record()`. The older Flask server calls them from `app.py`.

`prompt_hints` is an older collection of shared prompts from before the Firestore migration. It is still read, but new prompts always go to `promptHints`.

## Fields on every event log

`questionGenerations`, `difficultyEstimates` and `hintGenerations` all start with these:

| Field | Meaning |
|---|---|
| `eventType` | `question_generation`, `difficulty_estimation` or `hint_generation` |
| `environment` | `dev` or `prod` |
| `appVersion` | Version of the code that made the log |
| `userId` | Who did it. On AWS this is the signed-in instructor account, so it can be an email address |
| `userName` | Display handle shown in the top bar, e.g. `urban-wallaby` |
| `spreadsheetId` | The OATutor Google Sheet that was loaded |
| `lessonName` | The lesson (sheet tab) that was open |
| `promptId` | Shared prompt used, if any |
| `scratchpadId` | Scratch pad prompt this run came from. Joins to `scratchpadPromptHints` |
| `generationRunId` | Links all the logs from one click, e.g. a generation and its difficulty check |
| `promptHash` | Hash of the full request, to group identical runs |
| `clientTimestamp` | Time on the user's computer |
| `timestamp`, `serverTimestamp` | Time Firestore saved the log. Use this one for ordering |
| `durationMs` | How long the request took |
| `error` | Empty when it worked, otherwise the error type |

## `questionGenerations`

One log per Generate Questions click (or per batch, see `batchNumber`).

| Field | Meaning |
|---|---|
| `promptText` | Full text sent to the model, including the lesson examples |
| `userPromptText` | Only what the user typed (up to 20,000 characters) |
| `userPromptHash` | Hash of `userPromptText`, to group runs of the same prompt |
| `modelRequested`, `modelUsed` | Model the user picked, and the one that actually ran |
| `modelFallback`, `modelFallbackReason` | Whether a different model had to be used, and why |
| `temperature` | Model temperature |
| `questionsRequested` | How many questions were asked for |
| `useOriginalItemsAsTemplates`, `useGeneratedItemsAsTemplates` | Which questions were used as examples |
| `batchNumber` | Batch number when one click makes several requests |
| `skipCalibration` | `true` if the difficulty filter was off |
| `questions` | Each new question: `id`, `problemName`, `text`, `answer`, `answerType` |
| `questionCount` | Number of questions saved |

## `difficultyEstimates`

One log per difficulty check.

| Field | Meaning |
|---|---|
| `source` | `estimate_button` (Estimate Difficulty) or `after_generation` (difficulty filter) |
| `nRespondents` | Number of simulated students (default 150) |
| `model`, `temperature`, `tokenCap` | Settings for the simulated students |
| `userPromptHash` | Joins to the generation that made the questions, if any |
| `itemsScored` | IDs of the questions that got a score |
| `itemResults` | Each question: `id`, `problemName`, `text`, `answer`, `answerType`, `logit` (difficulty score), `band` (Very Easy to Very Hard), `scored`, `unscoredReason`, plus answer-key check fields when that check ran |
| `cellsTotal`, `cellsMissingCount` | Size of the student-by-question answer grid, and how many answers are missing. Only present when the Rasch model ran |
| `itemsTotal`, `itemsUnscored` | Used instead of the two fields above when there was no answer grid |
| `calibrationStatus` | Outcome of the Rasch model run |
| `respondentAbility` | Ability estimates for the simulated students |
| `answerKeyCheck` | Summary of the answer-key check, when it ran |

## `hintGenerations`

One log per Generate Hints click.

| Field | Meaning |
|---|---|
| `promptText`, `userPromptText`, `userPromptHash` | Same as in `questionGenerations` |
| `modelRequested`, `modelUsed`, `modelFallback`, `temperature` | Same as in `questionGenerations` |
| `hints` | Each hint or scaffold: `problemName`, `hintId`, `rowType` (`hint` or `scaffold`), `dependency`, `title`, `bodyText`, `answer`, `answerType`, `mcChoices` |
| `hintCount` | Number of hints saved |

Text fields in `questions`, `itemResults` and `hints` are cut at 1,000 characters.

## `scratchpadPromptHints`

One document per prompt run from the Prompt Scratch Pad. The document ID is the `scratchpadId`.

| Field | Meaning |
|---|---|
| `scratchpadId` | ID of this scratch pad prompt |
| `userMessages` | The prompt. Each message has `content`, `role`, `hidden`, `disabled`, `id` and times |
| `userId`, `userName`, `lessonName`, `spreadsheetId` | Who, and on which lesson |
| `isTextbookLevel` | Whether the prompt is for the whole sheet rather than one lesson |
| `lessonsTested` | Lessons the prompt was tried on |
| `status` | Always `sandbox` |
| `parentScratchpadId` | The scratch pad prompt this one was edited from |
| `childrenScratchpadIds` | Scratch pad prompts edited from this one |
| `committedPromptIds` | Shared prompts saved from this one. Joins to `promptHints` |
| `parentMissing` | `true` if the parent could not be found when saving |
| `userPromptHash`, `userPromptText`, `generationRunId` | Join keys to the event logs |
| `environment`, `appVersion`, `dateCreated` | When and where it was saved |

## `promptHints`

One document per prompt saved to the Shared Prompt Library.

| Field | Meaning |
|---|---|
| `userMessages`, `userId`, `userName`, `lessonName`, `spreadsheetId`, `isTextbookLevel` | Same as in `scratchpadPromptHints` |
| `status` | `active`, `archive` (replaced by the same user's newer prompt for that lesson, or archived by them) or `archive_admin` (removed by an admin) |
| `parentId` | The shared prompt this one was built from |
| `childrenIds` | Shared prompts built from this one |
| `parentMissing` | `true` if the parent could not be found when saving |
| `scratchpadId` | The scratch pad prompt it was saved from |
| `likedUsers` | User IDs that currently like it |
| `lessonsTested` | Lessons it was tried on |
| `model`, `temperature` | Model settings saved with the prompt |
| `userPromptHash`, `userPromptText`, `generationRunId` | Join keys to the event logs |
| `environment`, `appVersion`, `dateCreated` | When and where it was saved |

## Shared prompt history

Every Save makes a **new** `promptHints` document. Older versions are never overwritten, so the full history is kept:

- `parentId` and `childrenIds` link each version to the one it was built from, so you can trace how a shared prompt changed and who changed it.
- When a user saves a new prompt for a lesson, their previous `active` prompt for that lesson becomes `archive`. It is not deleted.
- Scratch pad edits are linked the same way through `parentScratchpadId` and `childrenScratchpadIds`, and `committedPromptIds` shows which scratch pad prompt became a shared one.

Known limits:

- `likedUsers` only shows who likes a prompt **now**. There is no record of when someone liked or unliked it.
- `status` and `lessonsTested` are updated in place, so there is no record of when they changed.
- Prompts saved before the Firestore migration may have `parentMissing: true` because their parent was not copied over.

## How the logs join

```
scratchpadPromptHints ──scratchpadId──▶ questionGenerations / difficultyEstimates / hintGenerations
        │                                        │
  committedPromptIds                       generationRunId links logs from one click
        ▼
   promptHints ──parentId──▶ promptHints (earlier version)
```

`userPromptHash` also groups every run of the same typed prompt across all collections.

## Exporting the logs

`abscribe_backend/abscribe_backend/export_logs.py` exports everything to CSV and JSON Lines. It only reads from Firestore.

```
cd abscribe_backend
export FIREBASE_SERVICE_ACCOUNT_PATH=/full/path/to/firebase_service_account.json
poetry run python -m abscribe_backend.export_logs --env prod --out exports
```

Options:

| Option | Meaning |
|---|---|
| `--env dev` or `--env prod` | Which logs to export. Default `dev` |
| `--since 2026-12-01`, `--until 2027-01-01` | Only records in this date range |
| `--collections promptHints scratchpadPromptHints` | Only these collections. Default all |
| `--keep-identities` | Keep user IDs and names. **Lab-internal only** |
| `--salt TEXT` | Keep anonymous codes the same across exports. Don't share the salt |

By default the export is safe to share outside the lab: `userId` (which can be an email) becomes a code like `u_3f9a1c2b4d5e`, `userName` is removed, and `likedUsers` uses the same codes. The same person gets the same code in every file, so records still join.

Each export makes a folder `exports/prompthive-{env}-{time}/` containing:

| File | Contents |
|---|---|
| `{collection}.jsonl` | Every record, with nested data kept as-is |
| `{collection}.csv` | One row per record. Lists and nested data are JSON text |
| `questionGenerations_questions.csv` | One row per generated question |
| `difficultyEstimates_items.csv` | One row per scored question |
| `hintGenerations_hints.csv` | One row per generated hint |
| `prompt_history.csv` | One row per shared prompt, oldest first, with `parentId`, likes, status and the prompt text |
| `manifest.json` | When it was exported, from which environment, date range, whether it was anonymised, and row counts |

The prompt text and generated content are **not** anonymised. Check them before sharing if users may have typed personal information into prompts.

## Rules

- Keep `PROMPTHIVE_FIRESTORE_ENV=dev` for all tests.
- Never delete logs in Firestore.
- Never commit Firebase key files or export folders to GitHub.
