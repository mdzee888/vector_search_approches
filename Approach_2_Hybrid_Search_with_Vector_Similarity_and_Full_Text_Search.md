# Hybrid Search with Vector Similarity and Full-Text Search: Complete Documentation

Your SQL query implements a hybrid search approach that combines semantic understanding (vector embeddings) with keyword precision (full-text search) to retrieve the most relevant documents. This approach addresses the limitations of using either method alone by leveraging both conceptual relevance and literal keyword matching.

## What is Hybrid Search?

Hybrid search merges dense semantic embeddings (understanding meaning and context) with sparse keyword representations (exact term matching) to deliver comprehensive and accurate information retrieval. While vector search excels at finding semantically similar content, it can struggle with specific terms like product codes or newly introduced terminology that weren't part of the embedding model's training. Full-text search complements this by ensuring precision for exact keyword matches.

## Why Use This Approach?

### Advantages of Hybrid Search

- **Semantic understanding**: Captures documents with similar meaning even when different vocabulary is used
- **Keyword precision**: Ensures exact matches for specific terms, codes, or technical jargon
- **Improved relevance**: Combines multiple ranking signals (cosine similarity, synonym matching, anchor terms) for better results
- **Flexibility**: Adapts to various query types from broad conceptual searches to precise technical lookups
- **Database integration**: Leverages PostgreSQL's native capabilities (pgvector + full-text search) without external systems

### Why This Specific Implementation?

Your query uses a multi-stage scoring system that:

1. Finds semantically similar documents using vector embeddings
2. Identifies keyword-relevant documents through synonym matching
3. Boosts documents containing high-value anchor terms
4. Combines all signals into a unified relevance score

## How It Works: Step-by-Step Breakdown

### Step 1: Vector Similarity Search

```sql
vector_search AS (
    SELECT 
        id, doc_id, content, metadata, search_vector, company_id,
        1 - (embedding <=> :embedding) AS cosine_similarity_score,
        ROW_NUMBER() OVER (ORDER BY embedding <=> :embedding) AS rank
    FROM org_data_page_wise_info_with_embeddings
    WHERE company_id = :company_id AND active_flag = 'Y'
    ORDER BY embedding <=> :embedding
    LIMIT 20
)
```

**Purpose**: Find the top 20 semantically similar documents using cosine distance.

**How it works**:
- The `<=>` operator calculates cosine distance between query embedding and document embeddings
- Lower distance = higher similarity (range: 0 to 2, where 0 is identical)
- Converts distance to similarity score: `1 - distance` (higher score = more similar)
- Assigns rank based on similarity order

**Key parameters**:
- `:embedding`: The vector representation of the user's query
- `company_id`: Filters results to specific organization

### Step 2: Synonym-Based Full-Text Search

```sql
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
)
```

**Purpose**: Find documents matching query synonyms using PostgreSQL full-text search.

**How it works**:
- `websearch_to_tsquery('english', :synonyms)` converts synonym text into searchable query
- `@@` operator checks if document's search_vector matches the query
- `ts_rank()` calculates relevance score based on keyword frequency and proximity
- Multiplies by 0.5 to weight synonym matches moderately
- Searches ALL documents (not just vector results) to catch keyword-specific matches

**Key parameters**:
- `:synonyms`: Alternative terms and related keywords for the query

### Step 3: Combine Results (Union)

```sql
combined_results AS (
    SELECT id, doc_id, content, metadata, search_vector, company_id
    FROM vector_search
    UNION
    SELECT id, doc_id, content, metadata, search_vector, company_id
    FROM synonym_search
)
```

**Purpose**: Create a unified set of candidate documents from both search methods.

**How it works**:
- `UNION` removes duplicates automatically (documents appearing in both searches)
- Results in a maximum of 40 unique documents (20 from each source)
- Ensures documents strong in either semantic meaning OR keyword matching are included

### Step 4: Calculate Comprehensive Scores

```sql
final_scoring AS (
    SELECT 
        cr.id, cr.doc_id, cr.content, cr.metadata, cr.company_id,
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
```

**Purpose**: Apply all scoring methods to the combined candidate set.

**How it works**:
- **Cosine similarity score**: Semantic relevance (0 to ~1, from vector search)
- **Synonym score**: Keyword match relevance (weighted 0.5x) for broader terms
- **Anchor score**: High-value keyword relevance (weighted 2.5x) for critical terms
- Uses `LEFT JOIN` so documents from synonym_search that aren't in vector_search get 0 for cosine score
- Recalculates synonym/anchor scores for ALL combined documents

**Key parameters**:
- `:anchors`: High-priority keywords that strongly indicate relevance (weighted 5x more than synonyms)

### Step 5: Final Ranking and Output

```sql
SELECT 
    id, doc_id, content, metadata, company_id, vector_rank,
    ROUND(cosine_similarity_score::numeric, 4) AS cosine_similarity_score,
    ROUND(synonym_score::numeric, 4) AS synonym_score,
    ROUND(anchor_score::numeric, 4) AS anchor_score,
    ROUND((cosine_similarity_score + synonym_score + anchor_score)::numeric, 4) AS total_score
FROM final_scoring
ORDER BY total_score DESC;
```

**Purpose**: Calculate final relevance score and rank all documents.

**How it works**:
- Total score = sum of all three scoring components
- Higher total score = more relevant document
- Rounds scores to 4 decimal places for readability
- Returns all scoring components for transparency and debugging

## Real-World Example: ESG Document Search

### Scenario

A user queries your ESG Navigator platform: "What are the company's carbon emission reduction targets?"

### Input Parameters

```python
# Query embedding (generated from user question)
embedding = generate_embedding("What are the company's carbon emission reduction targets?")

# Synonym terms (related concepts)
synonyms = "carbon emissions CO2 greenhouse gas GHG reduction targets goals"

# Anchor terms (high-priority exact matches)
anchors = "carbon emission reduction target scope 1 scope 2 scope 3"

company_id = 123
```

### Execution Flow

**Step 1 - Vector Search Results (Top 20 by semantic similarity)**:
- Document A: Sustainability report discussing emission reduction initiatives (similarity: 0.87)
- Document B: Climate action plan with decarbonization roadmap (similarity: 0.82)
- Document C: Annual report mentioning environmental goals (similarity: 0.75)
- ... (17 more documents)

**Step 2 - Synonym Search Results (Top 20 by keyword matching)**:
- Document D: Technical specification mentioning "GHG protocols" (ts_rank: 0.32)
- Document E: Policy document about "CO2 reduction" (ts_rank: 0.28)
- Document A: Also matches "greenhouse gas" (ts_rank: 0.25) [already in vector results]
- ... (17 more documents)

**Step 3 - Combined Results**: 35 unique documents (5 appeared in both searches)

**Step 4 - Final Scoring for Document A**:
- Cosine similarity: 0.87 (strong semantic match)
- Synonym score: 0.125 (0.25 × 0.5 weight)
- Anchor score: 0.625 (0.25 × 2.5 weight - contains "carbon emission reduction")
- **Total: 1.62**

**Step 4 - Final Scoring for Document F** (only in synonym search, contains exact anchor terms):
- Cosine similarity: 0.00 (not in top 20 vector results)
- Synonym score: 0.100 (0.20 × 0.5)
- Anchor score: 0.875 (0.35 × 2.5 - heavily matches "scope 1 scope 2 target")
- **Total: 0.975**

### Final Ranking Output

| Rank | Document | Total Score | Cosine | Synonym | Anchor |
|------|----------|-------------|--------|---------|--------|
| 1 | Document A | 1.6200 | 0.8700 | 0.1250 | 0.6250 |
| 2 | Document B | 1.4500 | 0.8200 | 0.1000 | 0.5300 |
| 3 | Document F | 0.9750 | 0.0000 | 0.1000 | 0.8750 |

**Key insight**: Document A ranks highest due to strong performance across all dimensions. Document F, despite not being semantically similar, ranks 3rd because it contains exact anchor terms - this is the power of hybrid search catching precise keyword matches that pure vector search might miss.

### Use Case Benefits

- **Semantic coverage**: Finds documents discussing "decarbonization" even without exact term "carbon reduction"
- **Keyword precision**: Ensures documents with specific terms like "Scope 1" or "Scope 2" are captured
- **Weighted importance**: Anchor terms ensure critical regulatory/compliance keywords boost relevance significantly
- **Transparency**: Individual scores help debug why certain documents ranked higher

This hybrid approach ensures your ESG Navigator retrieves both conceptually relevant documents and those containing specific ESG terminology, delivering comprehensive search results for compliance and reporting workflows.

## Required: Store Language Metadata

Add a language column to your table to track the language of each document. During query time, you'll need to handle multiple languages.

## Full Query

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
