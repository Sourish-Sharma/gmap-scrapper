# Google Maps Restaurant Scraper

## Overview

This project implements an asynchronous web scraper for extracting structured business data from Google Maps search results. It uses browser automation to navigate listings and collect relevant information such as business details, reviews, and media.

The system is designed to handle multiple listings concurrently while maintaining robustness through retry mechanisms and controlled interaction patterns.

---

## Features

* Asynchronous scraping using Python `asyncio`
* Parallel processing of multiple listings
* Extraction of structured business data:

  * Name
  * Address
  * Phone number
  * Website
  * Rating and review count
  * Review text
  * Images
* Retry handling for failed requests
* Output generation in CSV and JSON formats
* Optional per-entity JSON storage
* Containerized execution using Docker

---

## Technology Stack

* Python
* Playwright (Chromium automation)
* playwright-stealth
* Docker

---

## Running with Docker

### Build

```bash
docker build -t gmaps-scraper .
```

### Run

```bash
docker run -v "$(pwd)/output:/app/output" gmaps-scraper
```

The output will be written to the local `output/` directory.

---

## Configuration

The scraper accepts the following command-line arguments:

| Argument              | Description                  | Default               |
| --------------------- | ---------------------------- | --------------------- |
| `--query`             | Search query                 | Restaurants in Mumbai |
| `--headless`          | Run browser in headless mode | true                  |
| `--concurrency`       | Number of parallel tabs      | 5                     |
| `--max-retries`       | Retry attempts per listing   | 3                     |
| `--max-reviews`       | Maximum reviews per listing  | 5                     |
| `--save-per-business` | Save individual JSON files   | false                 |

Example:

```bash
docker run -v "$(pwd)/output:/app/output" gmaps-scraper \
  --query "Restaurants in New York" \
  --concurrency 5
```

---

## Output

The scraper generates the following files:

* `leads_<timestamp>.csv`
* `leads_<timestamp>.json`
* `data/` (per-business JSON files)
* `failed_<timestamp>.json` (log for fails)

---

You can also:
```bash
chmod +x run.sh
./run.sh
```

to run this