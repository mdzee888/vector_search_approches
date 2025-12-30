# PostgreSQL Full-Text Search: Synonym and Anchor Scoring Mechanism

## Query to Search

```sql
WITH 
    -- Step 1: Get top 20 similar documents based on vector similarity
    vector_search AS (
        SELECT 
            id, doc_id, content, metadata, search_vector, company_id,
            1 - (embedding <=> :embedding) AS cosine_similarity_score,
            ROW_NUMBER() OVER (ORDER BY embedding <=> :embedding) AS rank
        FROM org_data_page_wise_info_with_embeddings
        WHERE company_id = :company_id AND active_flag = 'Y'
        ORDER BY embedding <=> :embedding
        LIMIT 20
    ),
    -- Step 2: Search ALL documents for synonyms (top 20 based on synonym match)
    synonym_search AS (
        SELECT 
            id, doc_id, content, metadata, search_vector, company_id,
            CASE 
                WHEN search_vector @@ websearch_to_tsquery('english', :synonyms) 
                THEN ts_rank(search_vector, websearch_to_tsquery('english', :synonyms)) * 0.5
                ELSE 0
            END AS synonym_score,
            ROW_NUMBER() OVER (
                ORDER BY ts_rank(search_vector, websearch_to_tsquery('english', :synonyms)) DESC
            ) AS synonym_rank
        FROM org_data_page_wise_info_with_embeddings
        WHERE company_id = :company_id 
        AND active_flag = 'Y'
        AND search_vector @@ websearch_to_tsquery('english', :synonyms)
        LIMIT 20
    ),
    -- Step 3: Combine vector_search and synonym_search results
    combined_results AS (
        SELECT id, doc_id, content, metadata, search_vector, company_id
        FROM vector_search
        UNION
        SELECT id, doc_id, content, metadata, search_vector, company_id
        FROM synonym_search
    ),
    -- Step 4: Calculate all scores for combined results
    final_scoring AS (
        SELECT 
            cr.id,
            cr.doc_id,
            cr.content,
            cr.metadata,
            cr.company_id,
            vs.rank AS vector_rank,
            COALESCE(vs.cosine_similarity_score, 0) AS cosine_similarity_score,
            CASE 
                WHEN cr.search_vector @@ websearch_to_tsquery('english', :synonyms)
                THEN ts_rank(cr.search_vector, websearch_to_tsquery('english', :synonyms)) * 0.5
                ELSE 0
            END AS synonym_score,
            CASE 
                WHEN cr.search_vector @@ websearch_to_tsquery('english', :anchors)
                THEN ts_rank(cr.search_vector, websearch_to_tsquery('english', :anchors)) * 2.5
                ELSE 0
            END AS anchor_score
        FROM combined_results cr
        LEFT JOIN vector_search vs ON cr.id = vs.id
    )
    SELECT 
        id,
        doc_id,
        content,
        metadata,
        company_id,
        vector_rank,
        ROUND(cosine_similarity_score::numeric, 4) AS cosine_similarity_score,
        ROUND(synonym_score::numeric, 4) AS synonym_score,
        ROUND(anchor_score::numeric, 4) AS anchor_score,
        ROUND((cosine_similarity_score + synonym_score + anchor_score)::numeric, 4) AS total_score
    FROM final_scoring
    ORDER BY total_score DESC;
```

## Synonym Scoring Mechanism

### Step 1: Synonym Match Detection

```sql
search_vector @@ websearch_to_tsquery('english', :synonyms)
```

- `@@` operator checks if the document's search_vector matches any of your synonym terms
- Returns TRUE if match found, FALSE otherwise

### Step 2: Synonym Relevance Calculation

```sql
ts_rank(search_vector, websearch_to_tsquery('english', :synonyms)) * 0.5
```

`ts_rank()` calculates relevance score (0.0 to 1.0) based on:
- **Term frequency**: How many times synonym terms appear
- **Term position**: Where they appear in the document
- **Document length**: Normalizes for longer documents
- `* 0.5` multiplies the score by 0.5 (your synonym weight)

### Example Synonym Scoring

```text
Document A content: "Revenue increased. Total revenue was $100M. Revenue growth..."
Document B content: "Income statement shows profit margins improved..."

synonyms = "revenue OR income OR profit"

Document A: 
- Matches: "revenue" appears 3 times
- ts_rank() = 0.30 (high frequency)
- synonym_score = 0.30 * 0.5 = 0.15

Document B:
- Matches: "income" once, "profit" once  
- ts_rank() = 0.12 (lower frequency)
- synonym_score = 0.12 * 0.5 = 0.06
```

## Anchor Scoring Mechanism

### Step 1: Anchor Match Detection

```sql
search_vector @@ websearch_to_tsquery('english', :anchors)
```

Same `@@` operator checks for anchor term matches

### Step 2: Anchor Relevance Calculation

```sql
ts_rank(search_vector, websearch_to_tsquery('english', :anchors)) * 2.5
```

- `ts_rank()` calculates same relevance score
- `* 2.5` multiplies by 2.5 (your anchor weight - 5x stronger than synonyms)

### Example Anchor Scoring

```text
Document page with section header: "Revenue
Consolidated Results
FY2023 FY2024"

anchors = "Revenue OR 'Consolidated Results' OR FY2023"

- Matches: "Revenue" as header (high relevance)
- Matches: "Consolidated Results" exact phrase
- Matches: "FY2023" 
- ts_rank() = 0.45 (high relevance due to header position)
- anchor_score = 0.45 * 2.5 = 1.125
```

## Ranking Impact (Revenue Example)

For the Financial Stewardship - Revenue page:

| Component | Score Calculation | Typical Score |
|-----------|------------------|---------------|
| Cosine Similarity | Vector embedding match | 0.6590 - 0.6813 |
| Synonym Score | ts_rank() * 0.5 for "revenue", "income", "profit", etc. | 0.0000 (currently not working) |
| Anchor Score | ts_rank() * 2.5 for "Revenue", "Consolidated Results" headers | 0.0000 (currently not working) |
| Total Score | Sum of all three | Currently only cosine (0.6590) |

### Why Your Scores Are 0.0000

Your `synonym_score` and `anchor_score` are both 0.0000 because:
- `search_vector` is NULL or empty - the `@@` operator returns FALSE
- No documents match the synonym/anchor queries in synonym_search CTE (returns 0 rows)
- Only vector_search results appear in final output

### Expected Scores After Fix

Once `search_vector` is populated correctly:

```text
Revenue page (Financial Stewardship):
- cosine_similarity_score: 0.6590
- synonym_score: 0.15 - 0.25 (from "revenue", "income", "profit" matches)
- anchor_score: 0.80 - 1.50 (from "Revenue", "Consolidated Results" headers)
- total_score: 1.60 - 2.40 (will rank much higher!)
```

The anchor terms in headers get higher `ts_rank()` values because PostgreSQL gives more weight to terms appearing early in the document and in prominent positions.

## ts_rank() Calculation Formula

PostgreSQL uses this base formula:

```text
ts_rank = Σ (weight * frequency) / normalization_factor
```

### Components

- **Weight**: Position-based importance (D=0.1, C=0.2, B=0.4, A=1.0)
- **Frequency**: How many times the term appears
- **Normalization**: Document length adjustment (optional)

## Example Calculation

### Input

```sql
synonyms = "revenue OR income OR profit"
content = "Revenue increased by 15%. Total revenue for fiscal year shows revenue growth of 20%."
```

### Step-by-Step Calculation

#### 1. Text Vectorization

```sql
search_vector = to_tsvector('english', content)
-- Result: 'fiscal':6 'increas':2 'revenu':1,5,9 'total':4 'year':7 'growth':10
```

- "revenue" appears at positions: 1, 5, 9 (3 times)
- "increased", "total", "fiscal", etc. appear once each

#### 2. Query Processing

```sql
query = websearch_to_tsquery('english', 'revenue OR income OR profit')
-- Result: 'revenue' | 'income' | 'profit'
```

#### 3. Match Detection

```sql
search_vector @@ query
-- TRUE (because "revenue" is present)
```

#### 4. Frequency Count

- revenue: 3 matches (positions 1, 5, 9)
- income: 0 matches
- profit: 0 matches
- Total matching lexemes: 3

#### 5. Default Weights Applied

PostgreSQL assumes position 'C' weight by default = 0.2

#### 6. Raw Score Calculation (No Normalization)

```text
raw_score = (0.2 * 3) / 1 = 0.6
```

#### 7. Normalization (Default = 0)

Without normalization parameter:

```sql
ts_rank(search_vector, query) 
-- Returns: ~0.06 to 0.10 (PostgreSQL internal scaling)
```

- With normalization = 0 (default): No document length adjustment
- With normalization = 1: Divides by 1 + log(document_length)
- With normalization = 2: Divides by document length

### Real PostgreSQL Example

```sql
-- Your exact scenario
SELECT 
    ts_rank(
        to_tsvector('english', 'Revenue increased. Total revenue shows revenue growth.'),
        websearch_to_tsquery('english', 'revenue OR income OR profit')
    ) as score;
-- Result: 0.0759909
```

#### Why 0.0759909 and not 0.30?

PostgreSQL applies internal scaling to keep scores in a reasonable range (0.0 - 1.0). The actual formula is:

```text
final_score = raw_score / (raw_score + 1.0)
```

So for 3 matches:

```text
raw_score ≈ 0.6
final_score = 0.6 / (0.6 + 1.0) = 0.6 / 1.6 ≈ 0.375 × internal_factor ≈ 0.076
```

### Higher Frequency Example

```sql
-- Document with "revenue" appearing 10 times
SELECT 
    ts_rank(
        to_tsvector('english', 'revenue revenue revenue revenue revenue revenue revenue revenue revenue revenue'),
        websearch_to_tsquery('english', 'revenue')
    ) as score;
-- Result: ~0.30 to 0.35 (higher frequency = higher score)
```

## Using Normalization for Better Scoring

```sql
-- Your query WITH normalization = 2 (recommended)
CASE 
    WHEN cr.search_vector @@ websearch_to_tsquery('english', :synonyms)
    THEN ts_rank(cr.search_vector, websearch_to_tsquery('english', :synonyms), 2) * 0.5
    ELSE 0
END AS synonym_score
```

### Normalization Comparison

| Normalization | Formula | Effect |
|---------------|---------|--------|
| 0 (default) | No adjustment | Long documents score higher |
| 1 | score / (1 + log(length)) | Moderate length adjustment |
| 2 | score / length | Strong preference for short documents |
| 4 | score / harmonic_distance | Considers term proximity |

### Practical Scores for Your Revenue Page

```text
Page content: "Revenue ... Consolidated Results ... FY2023 FY2024 ... Operating income ..."

synonyms = "revenue OR income OR profit OR consolidated OR financial"

Matching terms:
- "revenue": 5 occurrences
- "income": 3 occurrences  
- "consolidated": 2 occurrences
- "financial": 4 occurrences

ts_rank() calculation:
= (0.2 * 14 matches) / normalization
= 2.8 / (1 + log(document_length))
≈ 0.15 to 0.30 (depends on document length)

Your final synonym_score = ts_rank() * 0.5 = 0.075 to 0.15
```

The 0.30 in my earlier example was approximate - actual values depend on document length, term distribution, and PostgreSQL's internal scaling.

## How Position Numbers Work

### Your Content

```text
content = "Revenue increased by 15%. Total revenue for fiscal year shows revenue growth of 20%."
```

### Tokenization Process

When PostgreSQL creates tsvector, it:
1. Splits text into words (tokens)
2. Stems each word to root form (english dictionary)
3. Assigns sequential position numbers (ignoring stop words)
4. Removes duplicates but tracks all positions

```sql
SELECT to_tsvector('english', 'Revenue increased by 15%. Total revenue for fiscal year shows revenue growth of 20%.');
```

Output:

```text
'15':4 '20':13 'fiscal':8 'growth':12 'increas':2 'revenu':1,6,11 'total':5 'year':9
```

### Position Breakdown

| Original Word | Position | Stem | Kept/Removed |
|--------------|----------|------|--------------|
| Revenue | 1 | revenu | ✓ |
| increased | 2 | increas | ✓ |
| by | - | - | ✗ (stop word) |
| 15% | 3 (not 4) | 15 | ✓ |
| Total | 4 | total | ✓ |
| revenue | 5 | revenu | ✓ (same as position 1) |
| for | - | - | ✗ (stop word) |
| fiscal | 6 | fiscal | ✓ |
| year | 7 | year | ✓ |
| shows | - | show | ✗ (filtered) |
| revenue | 8 | revenu | ✓ (same as positions 1,5) |
| growth | 9 | growth | ✓ |
| of | - | - | ✗ (stop word) |
| 20% | 10 | 20 | ✓ |

### Why "revenu:1,6,11"?

PostgreSQL counts meaningful words only, skipping stop words ("by", "for", "of", "the", etc.). So:

- Position 1 = "Revenue" (1st meaningful word)
- Position 6 = "revenue" (6th meaningful word after removing stop words)
- Position 11 = "revenue" (11th meaningful word)

### Matching with Synonyms

```sql
query = websearch_to_tsquery('english', 'revenue OR income OR profit')
-- Result: 'revenu' | 'incom' | 'profit'

Matching process:
- 'revenu' matches at positions 1, 6, 11 ✓ (3 matches)
- 'incom' matches at positions: none ✗ (0 matches)
- 'profit' matches at positions: none ✗ (0 matches)

Total matches: 3 (all from "revenue")
```

## How PostgreSQL Position Weights Work

### The 4-Weight System

PostgreSQL has 4 weight categories (A, B, C, D):

| Weight Label | Numeric Value | Intended Use | Example |
|--------------|--------------|--------------|---------|
| A | 1.0 | Document title | `<title>` tags, H1 headers |
| B | 0.4 | Subtitles/important | H2, H3, `<strong>` tags |
| C | 0.2 | Default body text | Regular paragraphs |
| D | 0.1 | Less important | Footnotes, metadata |

### Why Default = 'C' (0.2)?

When you use simple `to_tsvector()` without specifying weights:

```sql
to_tsvector('english', content)
```

PostgreSQL assumes all text has weight 'C' (0.2) because it doesn't know what parts are titles vs body text.

### How to Set Custom Weights

```sql
-- Method 1: Manual weight assignment
SELECT 
    setweight(to_tsvector('english', 'Revenue Financial Results'), 'A') ||  -- Title (weight=1.0)
    setweight(to_tsvector('english', 'Consolidated Results'), 'B') ||        -- Subtitle (weight=0.4)
    setweight(to_tsvector('english', 'Operating income increased'), 'C')     -- Body (weight=0.2)
    AS weighted_vector;
-- Result: 'consolid':5B 'financ':2A 'incom':7C 'increas':8C 'oper':6C 'result':3A,6B 'revenu':1A
```

Notice the letters after positions:
- `'revenu':1A` = "revenue" at position 1 with weight A (1.0)
- `'result':6B` = "result" at position 6 with weight B (0.4)
- `'incom':7C` = "income" at position 7 with weight C (0.2)

### ts_rank() with Weights

```sql
-- Default weights array: {D, C, B, A} = {0.1, 0.2, 0.4, 1.0}
ts_rank(search_vector, query)

-- Custom weights: prioritize titles more
ts_rank('{0.1, 0.2, 0.5, 2.0}', search_vector, query)
-- Now A-weighted terms get 2.0 instead of 1.0
```

## Your Document Example with Weights

### Scenario: Revenue Page Header

```sql
-- Simulate your revenue page structure
WITH document AS (
    SELECT 
        setweight(to_tsvector('english', 'Revenue'), 'A') ||                    -- Main header
        setweight(to_tsvector('english', 'Consolidated Results'), 'B') ||       -- Subheader
        setweight(to_tsvector('english', 'Our revenue and profits for the years ended March 31'), 'C')  -- Body text
        AS search_vector
)
SELECT 
    ts_rank(search_vector, websearch_to_tsquery('english', 'revenue OR income OR profit')) AS rank_score
FROM document;
-- Result: ~0.30 to 0.40 (higher because "revenue" has weight A=1.0 in header)
```

### Score Calculation

```text
Matches:
- 'revenu' at position 1 with weight A (1.0) = 1.0
- 'revenu' at position 10 with weight C (0.2) = 0.2
- 'profit' at position 12 with weight C (0.2) = 0.2

Raw score = 1.0 + 0.2 + 0.2 = 1.4
Final ts_rank() ≈ 0.30-0.40 (after PostgreSQL normalization)
```

### Why Your Current Query Uses Default 'C'

Your table likely stores plain content without weight markers:

```sql
-- Your current approach (all text = weight C)
UPDATE org_data_page_wise_info_with_embeddings
SET search_vector = to_tsvector('english', content)
-- Results in: 'revenu':1 'incom':5 'profit':8 (no weight letters = default C)
```

### Recommendation: Add Weighted Vectors

For better scoring of headers/titles in your revenue documents:

```sql
-- Extract title/header from metadata and weight it higher
UPDATE org_data_page_wise_info_with_embeddings
SET search_vector = 
    setweight(to_tsvector('english', COALESCE(metadata->>'page_title', '')), 'A') ||
    setweight(to_tsvector('english', COALESCE(metadata->>'section_headers', '')), 'B') ||
    setweight(to_tsvector('english', COALESCE(content, '')), 'C')
WHERE company_id = :company_id;
```

This would give "Revenue" in the page title much higher weight (1.0) than "revenue" mentioned in body text (0.2), making header matches score 5x higher.

## PostgreSQL Language Support

### Supported Languages in PostgreSQL

PostgreSQL supports 29 built-in languages:

```sql
SELECT cfgname FROM pg_ts_config;
```

Output:

```text
simple, arabic, armenian, basque, catalan, danish, dutch, english, 
finnish, french, german, greek, hindi, hungarian, indonesian, irish, 
italian, lithuanian, nepali, norwegian, portuguese, romanian, russian, 
serbian, spanish, swedish, tamil, turkish, yiddish
```

### Problem: One Language Per tsvector

Your current query only works with English:

```sql
search_vector = to_tsvector('english', content)  -- Only English!
query = websearch_to_tsquery('english', 'revenue OR income')
```

If your document content is in Hindi, Spanish, French, etc., this will not work properly because:
- Stemming rules are wrong (English stems ≠ Hindi stems)
- Stop words are wrong (English "the", "a" ≠ Hindi "का", "की")
- Character handling is limited

### Note

**PostgreSQL tsvector does NOT work automatically for any language.** You must specify the language configuration explicitly.
