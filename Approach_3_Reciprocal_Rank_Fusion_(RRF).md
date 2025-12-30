# Multi-Query Reciprocal Rank Fusion (RRF) for Semantic Search

This SQL query implements a Reciprocal Rank Fusion (RRF) algorithm that combines results from three parallel vector searches to improve document retrieval accuracy and relevance.

## What is RRF?

Reciprocal Rank Fusion is a rank-based data fusion method that combines multiple ranked search result lists into a single, more relevant result set. Instead of relying on a single search query, RRF aggregates rankings from multiple queries, giving higher scores to documents that consistently appear near the top across different searches.

## Why Use This Approach?

This multi-query RRF strategy addresses several limitations in traditional single-query retrieval:

- **Improved recall and precision**: By searching with multiple query variations (original, synonyms, and anchors), you capture documents that might be missed by a single search
- **Reduced query ambiguity**: Different query formulations help overcome semantic gaps and vocabulary mismatches
- **Consensus-based ranking**: Documents appearing highly ranked across multiple searches are likely more relevant than those highly ranked in just one search
- **Better RAG performance**: This enhances context quality for downstream LLM generation in Retrieval-Augmented Generation systems

## How It Works

The query executes in four stages:

### Stage 1: Parallel Vector Searches

Three separate vector searches run against the embeddings table, each using a different query embedding:

```sql
-- Original query vector search
vector_search AS (
    SELECT id, doc_id, content, metadata,
           ROW_NUMBER() OVER (ORDER BY embedding <=> :embedding) AS rank
    FROM org_data_page_wise_info_with_embeddings
    WHERE company_id = :company_id AND active_flag = 'Y'
    ORDER BY embedding <=> :embedding
    LIMIT 20
)
```

Each CTE retrieves the top 20 most similar documents using the `<=>` cosine distance operator and assigns a rank (1-20) based on similarity.

### Stage 2: Combine Results

All three result sets are merged using UNION ALL, creating a combined pool where documents may appear 1-3 times if found in multiple searches:

```sql
FROM (
    SELECT id, rank FROM vector_search
    UNION ALL
    SELECT id, rank FROM synonym_search
    UNION ALL
    SELECT id, rank FROM anchor_search
) combined
```

### Stage 3: Calculate RRF Scores

For each unique document ID, the RRF score is computed using the formula:

**RRF_score = ∑(1 / (k + rank_i))**

Where:
- **k = 60**: A smoothing constant that dampens the impact of lower-ranked documents
- **rank**: The document's position in each retrieval list (1-20)
- **N**: Number of lists the document appears in (1-3)

```sql
rrf_scores AS (
    SELECT id, SUM(1.0 / (60 + rank)) AS rrf_score
    FROM combined
    GROUP BY id
)
```

Documents appearing in multiple searches accumulate higher scores because their reciprocal ranks are summed.

### Stage 4: Final Ranking

The final SELECT joins the RRF scores with the original document data and sorts by the fused score:

```sql
SELECT e.id, e.doc_id, e.content, e.metadata, r.rrf_score
FROM rrf_scores r
JOIN org_data_page_wise_info_with_embeddings e ON r.id = e.id
ORDER BY r.rrf_score DESC
LIMIT 20
```

## Example Use Case

**Scenario**: ESG Navigator document retrieval for sustainability compliance queries

**User Query**: "What are our carbon emission reduction targets?"

**System Processing**:

1. **Query Expansion**:
   - Original: `:embedding` for "carbon emission reduction targets"
   - Synonym: `:synonym_embedding` for "GHG mitigation goals"
   - Anchor: `:anchor_embedding` for "climate action commitments"

2. **Parallel Retrieval**:
   - Vector search finds: Doc A (rank 2), Doc B (rank 5), Doc C (rank 12)
   - Synonym search finds: Doc A (rank 1), Doc D (rank 8)
   - Anchor search finds: Doc A (rank 3), Doc B (rank 7), Doc E (rank 10)

3. **RRF Calculation**:
   - Doc A: 1/(60+2) + 1/(60+1) + 1/(60+3) = 0.0161 + 0.0164 + 0.0159 = 0.0484
   - Doc B: 1/(60+5) + 1/(60+7) = 0.0154 + 0.0149 = 0.0303
   - Doc C: 1/(60+12) = 0.0139
   - Doc D: 1/(60+8) = 0.0147
   - Doc E: 1/(60+10) = 0.0143

4. **Final Result**: Documents ranked by RRF score: A, B, D, E, C

**Outcome**: Document A, which appeared highly ranked across all three searches, receives the highest score and is most likely to contain comprehensive information about carbon emission targets. This multi-faceted approach ensures robust retrieval even when user queries use different terminology than source documents.

## Multilingual Support with RRF Approach

Yes, the RRF approach is highly effective for multilingual document retrieval and is specifically recommended for cross-lingual search scenarios. Here's how it works and why it's beneficial for multilingual use cases.

### Why RRF Works Well for Multilingual Search

The Reciprocal Rank Fusion algorithm is particularly suited for multilingual environments because it:

- Ranks results fairly regardless of language-specific embedding characteristics
- Creates consensus rankings when different language models use incompatible scoring methods
- Balances multiple search paths democratically without requiring explicit language-specific weights

### How to Implement Multilingual RRF

#### Step 1: Use Multilingual Embedding Models

Replace your standard embedding model with a multilingual variant that maps text from different languages into a shared semantic vector space. Popular options include:

- **Multilingual E5**: Trained on 100+ languages, excellent for general-purpose retrieval
- **BGE-M3**: Supports dense, sparse, and multi-vector retrieval across languages
- **LaBSE (Language-agnostic BERT Sentence Embedding)**: Specifically designed for cross-lingual similarity
- **XLM-RoBERTa or paraphrase-multilingual-MiniLM**: Strong semantic alignment across languages

#### Step 2: Generate Embeddings in Multiple Languages

For a query like "carbon emission targets" (English), generate embeddings for:

```python
# Original query in user's language
:embedding = embed("carbon emission targets")  # English

# Translated variants or language-specific queries
:synonym_embedding = embed("objectifs d'émission de carbone")  # French
:anchor_embedding = embed("Kohlenstoffemissionsziele")  # German
```

The multilingual model ensures these vectors align semantically in the shared space, so English queries can retrieve French/German documents.

#### Step 3: Your Existing RRF Query Works As-Is

Your current SQL query structure remains unchanged:

```sql
WITH 
    vector_search AS (
        -- Searches English query against all documents
        SELECT id, doc_id, content, metadata,
               ROW_NUMBER() OVER (ORDER BY embedding <=> :embedding) AS rank
        FROM org_data_page_wise_info_with_embeddings
        WHERE company_id = :company_id AND active_flag = 'Y'
        ORDER BY embedding <=> :embedding LIMIT 20
    ),
    synonym_search AS (
        -- Searches French translation against all documents
        SELECT id, doc_id, content, metadata,
               ROW_NUMBER() OVER (ORDER BY embedding <=> :synonym_embedding) AS rank
        FROM org_data_page_wise_info_with_embeddings
        WHERE company_id = :company_id AND active_flag = 'Y'
        ORDER BY embedding <=> :synonym_embedding LIMIT 20
    ),
    -- ... rest of RRF logic remains the same
```

The multilingual embeddings in your `org_data_page_wise_info_with_embeddings` table will match queries across languages automatically.

### Multilingual RAG Example for ESG Navigator

**Scenario**: Your ESG Navigator system processes sustainability reports from global suppliers in multiple languages.

**Document Repository**:
- Doc A: English report - "We commit to 40% carbon reduction by 2030"
- Doc B: French report - "Nos objectifs incluent la réduction des émissions de GES"
- Doc C: German report - "Klimaschutzmaßnahmen zur CO2-Reduktion"

**User Query (in English)**: "What are carbon emission commitments?"

**Processing**:
1. Multilingual embedding model (e.g., BGE-M3) generates `:embedding` for English query
2. System optionally generates `:synonym_embedding` and `:anchor_embedding` for query variations
3. Vector search finds:
   - Doc A (rank 1) - Direct English match
   - Doc B (rank 3) - French document with semantic alignment
   - Doc C (rank 5) - German document with similar meaning
4. RRF scoring combines results, ensuring multilingual coverage without translation

**Result**: User receives relevant documents in all languages, with the LLM generation step handling final language presentation.

### Key Advantages for Your Use Case

For your ESG Navigator platform, multilingual RRF provides:

- **No translation overhead**: Dense embeddings without translation perform nearly as well as translation-based systems
- **Scalability**: Works across supplier documents in Hindi, English, and other languages your Indian and global partners use
- **Fair ranking**: Prevents language-specific biases where English documents might otherwise dominate results
- **Domain adaptation**: Fine-tune multilingual models on your ESG/sustainability corpus for better domain-specific performance

## Full Query

```sql
WITH 
    -- Vector search results with ranks
    vector_search AS (
        SELECT 
            id, doc_id, content, metadata,
            ROW_NUMBER() OVER (ORDER BY embedding <=> :embedding) AS rank
        FROM org_data_page_wise_info_with_embeddings
        WHERE company_id = :company_id AND active_flag = 'Y'
        ORDER BY embedding <=> :embedding
        LIMIT 20
    ),
    -- Synonym search results with ranks
    synonym_search AS (
        SELECT 
            id, doc_id, content, metadata,
            ROW_NUMBER() OVER (ORDER BY embedding <=> :synonym_embedding) AS rank
        FROM org_data_page_wise_info_with_embeddings
        WHERE company_id = :company_id AND active_flag = 'Y'
        ORDER BY embedding <=> :synonym_embedding
        LIMIT 20
    ),
    -- Anchor search results with ranks
    anchor_search AS (
        SELECT 
            id, doc_id, content, metadata,
            ROW_NUMBER() OVER (ORDER BY embedding <=> :anchor_embedding) AS rank
        FROM org_data_page_wise_info_with_embeddings
        WHERE company_id = :company_id AND active_flag = 'Y'
        ORDER BY embedding <=> :anchor_embedding
        LIMIT 20
    ),
    -- RRF fusion
    rrf_scores AS (
        SELECT 
            id,
            SUM(1.0 / (60 + rank)) AS rrf_score
        FROM (
            SELECT id, rank FROM vector_search
            UNION ALL
            SELECT id, rank FROM synonym_search
            UNION ALL
            SELECT id, rank FROM anchor_search
        ) combined
        GROUP BY id
    )
SELECT 
    e.id,
    e.doc_id,
    e.content,
    e.metadata,
    r.rrf_score
FROM rrf_scores r
JOIN org_data_page_wise_info_with_embeddings e ON r.id = e.id
ORDER BY r.rrf_score DESC
LIMIT 20;
```