# Multi-Embedding Hybrid Search: Comprehensive Documentation

## Table of Contents
- [What Is This Approach?](#what-is-this-approach)
- [Why Use This Approach?](#why-use-this-approach)
- [How It Works](#how-it-works)
- [Step-by-Step Execution Flow](#step-by-step-execution-flow)
- [Real-World Example Use Case](#real-world-example-use-case)
- [Where This Approach Is Used](#where-this-approach-is-used)
- [Performance Optimization Tips](#performance-optimization-tips)
- [Full Query](#full-query)

---

## What Is This Approach?

This is a **Multi-Embedding Hybrid Vector Search** system that combines three complementary search strategies to maximize retrieval accuracy and recall. The query uses PostgreSQL with pgvector extension to perform semantic similarity searches across document embeddings using multiple query representations (main query, synonyms, and anchor context).

---

## Why Use This Approach?

### Problem It Solves

Traditional single-embedding vector search can miss relevant documents due to:

- **Query ambiguity**: User queries may not use exact terminology found in documents
- **Semantic gaps**: Single embeddings may not capture all contextual meanings
- **Vocabulary mismatch**: Documents use different terms than the query for the same concept

### Benefits

- **Improved recall**: Synonym expansion captures documents with alternative terminology
- **Better precision**: Anchor embeddings provide domain-specific context to refine results
- **Balanced scoring**: Weighted combination of multiple similarity scores reduces false negatives
- **Union strategy**: Combining top results from different embeddings ensures comprehensive coverage

---

## How It Works

### Architecture Overview

The query implements a 4-stage pipeline with weighted multi-vector retrieval:

### Stage 1: Primary Vector Search

```sql
vector_search AS (
    SELECT 
        id, doc_id, content, metadata, search_vector, company_id, embedding,
        1 - (embedding <=> :embedding) AS cosine_similarity_score,
        ROW_NUMBER() OVER (ORDER BY embedding <=> :embedding) AS rank
    FROM org_data_page_wise_info_with_embeddings
    WHERE company_id = :company_id AND active_flag = 'Y'
    ORDER BY embedding <=> :embedding
    LIMIT 20
)
```

**Purpose**: Retrieve top 20 most semantically similar documents to the main query embedding.

**Key operations**:
- `<=>` operator: Cosine distance calculation provided by pgvector
- `1 - distance`: Converts distance to similarity score (higher = more similar)
- `ROW_NUMBER()`: Tracks ranking position for later analysis

### Stage 2: Synonym Expansion Search

```sql
synonym_search AS (
    SELECT 
        id, doc_id, content, metadata, search_vector, company_id, embedding,
        (1 - (embedding <=> :synonym_embedding)) * 0.5 AS synonym_similarity_score,
        ROW_NUMBER() OVER (ORDER BY embedding <=> :synonym_embedding) AS synonym_rank
    FROM org_data_page_wise_info_with_embeddings
    WHERE company_id = :company_id AND active_flag = 'Y'
    ORDER BY embedding <=> :synonym_embedding
    LIMIT 20
)
```

**Purpose**: Capture documents using alternative terminology via synonym-enriched query embeddings.

**Key details**:
- **Weight factor 0.5**: Synonym matches are considered supportive signals, not primary matches
- **Separate top-20**: Independent retrieval ensures synonym-matched docs aren't crowded out by main query results

### Stage 3: Result Combination

```sql
combined_results AS (
    SELECT id, doc_id, content, metadata, search_vector, company_id, embedding
    FROM vector_search
    UNION
    SELECT id, doc_id, content, metadata, search_vector, company_id, embedding
    FROM synonym_search
)
```

**Purpose**: Create unified candidate set from both search strategies.

**Key behavior**:
- `UNION` (not `UNION ALL`): Automatically deduplicates documents appearing in both result sets
- **Result size**: Up to 40 documents maximum (20 from each CTE), but typically 30-35 after deduplication

### Stage 4: Composite Scoring

```sql
final_scoring AS (
    SELECT 
        cr.id, cr.doc_id, cr.content, cr.metadata, cr.company_id,
        vs.rank AS vector_rank,
        COALESCE(vs.cosine_similarity_score, 0) AS cosine_similarity_score,
        COALESCE((1 - (cr.embedding <=> :synonym_embedding)) * 0.5, 0) AS synonym_score,
        COALESCE((1 - (cr.embedding <=> :anchor_embedding)) * 2.5, 0) AS anchor_score
    FROM combined_results cr
    LEFT JOIN vector_search vs ON cr.id = vs.id
)
```

**Purpose**: Calculate all three similarity components for every candidate document.

**Scoring components**:
- **Cosine similarity (weight 1.0)**: Primary semantic match to user query
- **Synonym score (weight 0.5)**: Alternative terminology match - conservative weight prevents over-weighting paraphrases
- **Anchor score (weight 2.5)**: Domain/context alignment - highest weight to prioritize contextually relevant documents

**Why LEFT JOIN?**: Documents from `synonym_search` that weren't in `vector_search` will have NULL cosine scores, which `COALESCE` converts to 0.

### Final Selection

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

**Purpose**: Rank all candidates by composite score and return for application-level processing.

**Output characteristics**:
- **Total score range**: 0.0 to 4.0 (sum of all weighted similarities)
- **Sorted descending**: Highest relevance documents first
- **Transparent scoring**: All component scores visible for debugging and tuning

---

## Step-by-Step Execution Flow

### Step 1: Query Preparation (Application Layer)

```python
# Generate embeddings for the user query
main_embedding = generate_embedding(user_query)  # e.g., "carbon emissions reporting"

# Generate synonym-expanded query embedding
synonyms = generate_synonyms(user_query)  # "carbon footprint, GHG disclosure, emissions data"
synonym_embedding = generate_embedding(synonyms)

# Generate anchor embedding for domain context
anchor_context = get_domain_context(user_query)  # "ESG sustainability environmental reporting"
anchor_embedding = generate_embedding(anchor_context)
```

### Step 2: Vector Search Execution
Database retrieves top 20 documents closest to main query embedding using cosine distance.

### Step 3: Synonym Search Execution
Database retrieves top 20 documents closest to synonym-enriched embedding, capturing alternative phrasings.

### Step 4: Union and Deduplication
Combined candidate pool of 20-40 unique documents (duplicates removed automatically).

### Step 5: Multi-Score Calculation
Every candidate document scored against all three embeddings to create comprehensive relevance profile.

### Step 6: Ranking and Return
Documents sorted by composite score, returning most relevant results first.

---

## Real-World Example Use Case

### Scenario: ESG Document Search System

**User Query**: "How do we track scope 3 emissions?"

**Context**: Company using ESG Navigator platform needs to find internal sustainability documentation.

### Execution Example

#### Input Parameters

```python
company_id = 12345
user_query = "How do we track scope 3 emissions?"

# Generated embeddings
embedding = [0.023, -0.145, 0.892, ...]  # 768-dim vector

# Synonym expansion: "scope 3, value chain emissions, indirect emissions, supply chain carbon"
synonym_embedding = [0.034, -0.132, 0.876, ...]

# Anchor context: "ESG reporting sustainability greenhouse gas accounting"
anchor_embedding = [0.041, -0.118, 0.903, ...]
```

#### Retrieval Results

**Vector Search Top 3**:
1. Document: "Scope 3 Emissions Methodology" (cosine: 0.89)
2. Document: "Carbon Accounting Framework" (cosine: 0.84)
3. Document: "Supplier Emissions Data Collection" (cosine: 0.82)

**Synonym Search Top 3**:
1. Document: "Value Chain Carbon Footprint Guide" (synonym: 0.88 → weighted: 0.44)
2. Document: "Indirect Emissions Tracking Procedures" (synonym: 0.85 → weighted: 0.425)
3. Document: "Scope 3 Emissions Methodology" (duplicate, will be merged)

#### Combined Scoring

| Document | Cosine | Synonym | Anchor | Total | Rank |
|----------|--------|---------|--------|-------|------|
| Scope 3 Emissions Methodology | 0.89 | 0.44 | 0.91 | 2.24 | 1 |
| Value Chain Carbon Footprint | 0.73 | 0.44 | 0.88 | 2.05 | 2 |
| Carbon Accounting Framework | 0.84 | 0.38 | 0.79 | 2.01 | 3 |
| Supplier Emissions Data | 0.82 | 0.41 | 0.75 | 1.98 | 4 |

**Winner**: "Scope 3 Emissions Methodology" - high scores across all dimensions indicate comprehensive match.

### Why This Worked

- **Main query**: Directly matched "scope 3 emissions" terminology
- **Synonym expansion**: Also captured "value chain carbon footprint" document that uses different vocabulary
- **Anchor context**: Boosted ESG/sustainability-focused documents over generic carbon tracking guides

---

## Where This Approach Is Used

### Industry Applications

- **Enterprise search systems**: Internal knowledge bases where documents use varied terminology across departments.
- **Compliance platforms**: Regulatory document retrieval requiring high recall for audit purposes (e.g., ESG Navigator).
- **Healthcare information systems**: Medical records search where synonym expansion captures different diagnostic terminologies.
- **E-commerce recommendations**: Product search combining exact matches, synonyms, and user preference anchors.

### Technical Use Cases

- **RAG (Retrieval-Augmented Generation)**: Providing LLMs with comprehensive context by retrieving diverse relevant documents
- **Semantic code search**: Finding code snippets using multiple query reformulations
- **Legal document discovery**: Ensuring all relevant case law is retrieved despite terminology variations

---

## Performance Optimization Tips

### Indexing Strategy

```sql
-- Create HNSW index for faster approximate nearest neighbor search
CREATE INDEX ON org_data_page_wise_info_with_embeddings 
USING hnsw (embedding vector_cosine_ops);
```

This index reduces query time from seconds to milliseconds for large document collections.

### Weight Tuning Recommendations

- **Cosine weight (1.0)**: Baseline - always include main query similarity
- **Synonym weight (0.3-0.7)**: Lower for technical domains, higher for consumer content
- **Anchor weight (1.5-3.0)**: Higher when domain context is critical, lower for general search

### When to Use Each Component

| Scenario | Cosine | Synonym | Anchor |
|----------|--------|---------|--------|
| Technical documentation | High | Low | High |
| General knowledge base | High | High | Medium |
| Domain-specific compliance | High | Medium | Very High |
| Multi-language content | High | Very High | Medium |

This hybrid approach ensures maximum retrieval quality by combining semantic understanding, vocabulary flexibility, and contextual relevance in a single query.

---

## Full Query

```sql
WITH 
    -- Step 1: Get top 20 similar documents based on main query embedding (as is)
    vector_search AS (
        SELECT 
            id, doc_id, content, metadata, search_vector, company_id, embedding,
            1 - (embedding <=> :embedding) AS cosine_similarity_score,
            ROW_NUMBER() OVER (ORDER BY embedding <=> :embedding) AS rank
        FROM org_data_page_wise_info_with_embeddings
        WHERE company_id = :company_id AND active_flag = 'Y'
        ORDER BY embedding <=> :embedding
        LIMIT 20
    ),
    -- Step 2: Synonym similarity search using synonym embedding (top 20)
    synonym_search AS (
        SELECT 
            id, doc_id, content, metadata, search_vector, company_id, embedding,
            (1 - (embedding <=> :synonym_embedding)) * 0.5 AS synonym_similarity_score,
            ROW_NUMBER() OVER (ORDER BY embedding <=> :synonym_embedding) AS synonym_rank
        FROM org_data_page_wise_info_with_embeddings
        WHERE company_id = :company_id AND active_flag = 'Y'
        ORDER BY embedding <=> :synonym_embedding
        LIMIT 20
    ),
    -- Step 3: Combine vector_search and synonym_search results
    combined_results AS (
        SELECT id, doc_id, content, metadata, search_vector, company_id, embedding
        FROM vector_search
        UNION
        SELECT id, doc_id, content, metadata, search_vector, company_id, embedding
        FROM synonym_search
    ),
    -- Step 4: Calculate all scores for combined results (anchor applies to combined set)
    final_scoring AS (
        SELECT 
            cr.id,
            cr.doc_id,
            cr.content,
            cr.metadata,
            cr.company_id,
            vs.rank AS vector_rank,
            COALESCE(vs.cosine_similarity_score, 0) AS cosine_similarity_score,
            COALESCE((1 - (cr.embedding <=> :synonym_embedding)) * 0.5, 0) AS synonym_score,
            COALESCE((1 - (cr.embedding <=> :anchor_embedding)) * 2.5, 0) AS anchor_score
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