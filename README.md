# Brochure Agent

Turn listing emails, documents and property photos into an editable, two-page Word brochure. The website uses the office’s handmade landscape Letter layout for every property. Open the site in a browser, enter the **Office password** on the first screen and choose **Unlock workspace**. You can then prepare and download a brochure.

## Make a brochure

1. Paste the listing email or notes, or add PDF, DOCX, TXT or EML files. An EML can include PDF, DOCX or TXT attachments. Add property photos separately.
2. Choose **Draft with AI**. The app reads listing sheets, including scanned PDFs, selects a cover and up to ten inside photos, and writes copy and captions. **Enter details manually** opens the same form.
3. Review the facts, measurements and captions. Check any flagged omissions or conflicting details. Open **Photos and captions** to change assignments. Keep units and labels in the price, measurements and area fields.
4. Choose **Download Word brochure**. Open the DOCX in Word and check both pages in Print Preview before printing. Choose **Start another brochure** for the next property.

The form supports up to 30 candidate photos and ten source documents, including attachments inside emails. The browser resizes photos automatically. Each upload is limited to 4.25 MB including documents and form data. If a listing PDF is too large, export the relevant pages or paste its text. The draft lives in the current tab until you close, refresh or start another brochure.

## Deploy on Vercel

1. Sign in to Vercel and import the existing GitHub repository **Shup04/Brochure-Agent**. Choose the repository root and the **FastAPI** preset. Use `main` as the production branch. [Vercel project import](https://vercel.com/new)
2. Under **Settings → Environment Variables**, set the values below in the environments you plan to use. Generate a long, unique `BROCHURE_PASSWORD` and share it privately with the person preparing brochures.
3. Deploy, open the project URL, and check a manual download and an AI draft. Redeploy after changing environment variables. Later pushes to the connected production branch update the site. [Vercel’s FastAPI deployment guide](https://vercel.com/docs/frameworks/backend/fastapi)

| Variable | Purpose |
| --- | --- |
| `BROCHURE_PASSWORD` | Office passphrase for drafting and downloading on Vercel. |
| `OPENAI_API_KEY` | Server-side API key for AI drafting. Manual entry and export also work without a key. |
| `OPENAI_MODEL` | Optional override. The default is `gpt-6.2-sol`. An override must support the Responses API, PDFs, images, structured output and medium reasoning effort. |

AI drafting sends the supplied source text, PDF pages and resized photos to the configured OpenAI service. The app uses one structured Responses API request with `store=False`. Model charges apply. Manual entry sends the completed fields and selected photos only to the brochure server for document assembly. The app uses no listing database and returns downloads with private, no-store cache headers. [GPT-6.2 Sol model details](https://developers.openai.com/api/docs/models/gpt-6.2-sol)

## The Word template

The reusable template comes from the handmade office brochure. Its tables, font definitions, run formatting, image frames, page settings, team card and decorative artwork come directly from the original Word file. Listing text goes into the existing runs, and selected photos are cropped to the existing frames. The reference listing and its property photos are cleared from the reusable copy. Missing fields and unused photo spaces stay blank. [Reusable Word template](templates/brochure.docx)

The fixed layout has eleven summary bullets, ten gallery captions, eight visible inclusion lines, and room lists for two levels with nine and six rows. Before export, the app estimates printed text widths and the space used by the description bullets. It flags entries likely to clip so you can shorten them at the original font size. Word’s font availability can still affect line breaks. Install the office’s usual fonts on the computer used for printing.

## Run locally

Use Python 3.14. From the repository root, create a virtual environment and install the dependencies.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`. Set the variables above in the server environment to enable AI drafting and use the same passphrase flow as the hosted site. [.env.example](.env.example)

Run the offline regression suite with `python -m unittest discover -s tests -v`. It covers source parsing, photo and caption assignment, property-age calculation, request handling, access control and Word output. The original-format comparison runs when the private reference is present at `inputs/108 Thor Drive.docx`.
