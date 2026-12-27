# datasheet-agent

Ask questions about MOSFET specifications across 30 PDF datasheets. Each answer cites
the part number and page. If the datasheets lack enough information, the agent returns
“not found.”

```powershell
python src/ask.py "What is the maximum Rds(on) for the IRLZ44N at VGS = 5 V?"
```

The CLI prints the value and labels the source in Vietnamese.

```text
25 mΩ
Nguồn: IRLZ44N trang 2
```

## How it works

1. `ingest.py` splits each PDF page into chunks of about 400 tokens, embeds them with
   BGE-M3, and stores the vectors in a local Qdrant database.
2. `retrieve.py` retrieves the five most relevant chunks for each part number in the
   question. If the question names no parts, it retrieves five chunks across all datasheets.
3. `ask.py` sends the chunks to Gemini (`gemini-3.5-flash-lite`) and receives a JSON
   response with the answer, unit, and sources. It rejects unknown part numbers before
   calling Gemini.

## Results (v0.1-baseline)

The evaluation set contains 30 development questions and 20 held-out test questions.
We ran the test set once.

| Metric | Dev | Test |
|---|---|---|
| Page-level recall@5 | 32/42 (76%) | 23/28 (82%) |
| Answer accuracy | 17/24 (71%) | **11/16 (69%)** |
| Citation accuracy | 24/27 (89%) | 19/19 (100%) |
| Correct abstentions | 6/6 (100%) | 3/4 (75%) |
| Median latency | 2.2 s | 2.0 s |

### Answer accuracy by question type

| Split | Lookup | Compare | Calculate | Filter |
|---|---|---|---|---|
| Dev | 10/11 | 4/5 | 3/4 | 0/4 |
| Test | 6/7 | 3/3 | 1/3 | 1/3 |

Of the 13 incorrect answers, seven came from retrieval failures, five from reading
the wrong table column, and one from a calculation error. Filter questions accounted
for six of the seven retrieval failures. See the [error analysis](results/baseline_errors.md).

A script checked the AI-generated reference answers, but human review is incomplete.

## Setup

Use Python 3.12 and a CUDA-capable NVIDIA GPU. The baseline ran on an RTX 3050 with
4 GB of VRAM.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install torch==2.16.0 --index-url https://download.pytorch.org/whl/cu132
pip install pymupdf==2.3 sentence-transformers==6.3.0 qdrant-client==1.21.0 python-dotenv==1.2.4 google-genai==3.12.0
```

1. Copy `.env.example` to `.env` and set `GEMINI_API_KEY`.
2. Download each PDF listed in [data/sources.csv](data/sources.csv) from its `url`
   and save it in `data/pdf/` using the corresponding `filename`. The repository
   excludes the PDFs.
3. Run `python src/ingest.py` to build the index.

## Usage

```powershell
# Ask a question. Add --json for structured output.
python src/ask.py "What is the maximum Rds(on) for the IRLZ44N at VGS = 5 V?"

# Evaluate all 30 development questions (about 3 minutes).
python src/run_eval.py

# Run unit tests after downloading and indexing the PDFs.
Set-Location src
python -m unittest
```
