# Sales Intelligence Automator

This tool takes a list of leads, looks up each company's website, and uses an LLM to write a short sales brief for each one. A brief covers what the company does, its main product or service, who its customers are, whether it's a relevant B2B lead (yes/no), and three questions a rep could ask on a discovery call.

Leads can be website URLs or just a company name and city, like `Joe's Plumbing – Tampa FL`. For name-only leads, the tool searches Google to find the website first using serp api.

![Web UI](docs/image1.png)

## Project structure

```
app/
  main.py            FastAPI app, serves the API and the UI
  config.py          settings from environment variables
  db.py, models.py   database setup and tables
  schemas.py         Pydantic models, including the SalesBrief the LLM must return
  api/routes.py      API endpoints
  pipeline/          parse lead -> find website -> scrape -> clean -> run LLM
  llm/               Gemini client and prompts
  static/            web UI (HTML, CSS, JS)
data/sample_leads.txt   the 15 leads from the assignment
docs/                   screenshots and exported results from a full run
.devcontainer/          Codespaces setup
docker-compose.yml      Postgres (and the app, for a local run)
```

## Dependencies

The backend is Python with FastAPI, and data is stored in PostgreSQL through SQLAlchemy. Scraping uses httpx, BeautifulSoup and trafilatura. The LLM is Google Gemini (via the `google-genai` package), and SerpAPI is used to find websites for leads that don't include a URL. Everything is in `requirements.txt`.

You need two API keys, both of which have free tiers: a Gemini key from Google AI Studio, and a SerpAPI key from serpapi.com.

## How to install and run

The easiest way is GitHub Codespaces. Add `GEMINI_API_KEY` and `SERPAPI_KEY` as Codespaces secrets (repo Settings -> Secrets and variables -> Codespaces), then create a codespace. It installs the Python packages and starts Postgres automatically. Then run:

```bash
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

and open the forwarded port 8000.

To run it locally instead, copy `.env.example` to `.env`, fill in the two keys, and run `docker compose up --build`. The app will be at http://localhost:8000.

You can also run it from the terminal without the UI: `python -m app.pipeline.orchestrator` processes the sample leads and prints a summary.

## How to use the web interface

Paste leads into the text box (one per line), click "Load sample leads", or upload a .txt or .csv file. Then click "Run analysis". The job runs in the background, and each card updates as its lead is processed. When a lead is done, its card shows the brief, and "Evidence & sources" shows the facts the decision was based on and which pages were read. You can filter by qualified, not qualified or not found, export everything as CSV or JSON, and reopen earlier runs from "Recent runs".

## Results

I ran all 15 assignment leads. The tool produced 9 briefs: 6 qualified as B2B and 3 not. The other 6 had no brief, because the site blocked the scraper, the page had no readable text, or no matching website was found. In those cases the tool records the reason instead of guessing. The full output is in `docs/sales-briefs-2d9e7ffd.csv` and `.json`.

## Design Notes

The system is a FastAPI app with a simple pipeline. Each lead is parsed, its website is found (from the input or through a SerpAPI search), the homepage and a few useful subpages like About and Services are scraped, the text is cleaned, and the result is sent to Gemini to write the brief. When you start a run, the API creates a job, returns right away, and processes the leads in the background a few at a time while the UI polls for progress. Every step is saved in Postgres, so you can see which URL was used, which pages were read and why something failed. I kept the pipeline separate from the API so it could later be triggered from a CRM or a scheduled job, and the CSV/JSON export is a simple first step towards that.

I picked FastAPI because it's async, which helps when scraping many sites at once, and because Pydantic lets me define the exact shape the LLM's answer must have. For scraping I used httpx with trafilatura, which is good at removing menus, footers and cookie banners. BeautifulSoup is the fallback for small sites that trafilatura misreads, and lines repeated across pages are dropped as boilerplate. I chose Gemini Flash because it has a free tier, so anyone can run the project without billing, and because it can return JSON that follows a schema. The LLM is used in only one place, to turn the cleaned website text into the brief. It sits behind a small interface, so switching to another model (Bedrock, OpenAI) only takes one new class. I didn't use LangChain because there's only one LLM call and the flow is straightforward.

For edge cases, the parser handles messy input such as HTML entities, missing `https://`, duplicates, and names with a description and location. If a site doesn't load, the scraper tries the www, non-www and http versions. Instead of expecting fixed page URLs, it ranks links by keywords like "about", "services" and "commercial", which handles sites with different layouts. Search results from directories like Yelp or Facebook are skipped, and a result is only accepted if the company name matches the domain or title. To keep the LLM strict, the prompt defines what counts as a qualified lead, tells the model to use only the website content and to answer "no" when unsure, and treats the website text as data rather than instructions. The answer must match a fixed schema at low temperature, and Pydantic checks it for contradictions: for example, a lead can't be marked B2C and qualified, or qualified without evidence, and it must have exactly three different questions. If a check fails, the model gets one retry with the specific error. Each brief also includes a confidence level, a data-quality rating and evidence, so a rep can see why a lead was or wasn't qualified.

Since the assignment didn't define an ideal customer profile, I assumed a lead qualifies if it mainly sells to businesses or has a clear commercial service line. That's one setting in `app/llm/prompts.py`. The main limitations are that some sites block bots or need JavaScript to load, the search checks the company name but not the city (so "Acme Roofing – Dallas" matched a company in New York), and background jobs run inside the web server. With more time I would verify the location before accepting a website, add a headless browser (Playwright) for blocked or JavaScript-heavy sites, move jobs to a proper queue, build a small labelled test set to measure how accurate the qualification is, and connect the output to a CRM like HubSpot.
