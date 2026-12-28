# The demo, step by step

`recruiter-ai-demo.mp4`: 2 min 8 s, 1080p, no sound. Captions are part of the picture.

| Time | Step | What to notice |
|---|---|---|
| 0:04 | Create a role | The model drafts; the recruiter confirms the requirements |
| 0:20 | Import 11 résumés | Files are read by background jobs, then sorted into groups without scores |
| 0:36 | Inspect evidence | Each quote beside the résumé it comes from |
| 0:58 | A résumé with gaps | "Partly shown" leads to a drafted question that waits for approval |
| 1:18 | Shortlist | The recruiter gives a reason. It is stored beside the model's read |
| 1:26 | Ask questions | "Who has on-call experience?", a comparison, and a question about age, which is declined |
| 1:46 | Browser extension | A person is added from the popup and read like the others |
| 2:02 | What it doesn't show | Limits of the evaluation and the product |

## How it was recorded

A script drove the application in Chrome, running from this repository with Docker Compose and calling
`gemini-3.5-flash-lite`. The answers are the application's own.

- Every person, employer and résumé is invented.
- Waiting for the model is sped up, by up to four times, where the caption says so.
- The pointer, captions and first and last cards were added for the recording.
- The extension's popup was opened in its own tab to be recorded.
