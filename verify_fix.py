#!/usr/bin/env python3
"""Verify that product names are now in the embeddings and search is improved."""

from app_backend import load_settings, get_es_client
from sentence_transformers import SentenceTransformer
import json

settings = load_settings()
es = get_es_client(settings)
index = settings['app']['index_name']
model = SentenceTransformer(settings['app']['model_name'])

# Get total doc count
info = es.count(index=index)
total = info['count']
print(f"Total documents: {total}\n")

# Test searches - vector search with different terms
test_queries = [
    "mobile phone smartphone",
    "laptop computer notebook",
    "gaming device",
]

for query_text in test_queries:
    print(f"=== SEARCH: '{query_text}' ===")
    
    # Get vector for query
    query_vector = model.encode(query_text).tolist()
    
    # Vector search
    results = es.search(
        index=index,
        body={
            'query': {
                'knn': {
                    'DescriptionVector': {
                        'vector': query_vector,
                        'k': 5
                    }
                }
            },
            '_source': ['source', 'Name', 'ProductName', 'Brand', 'Details']
        },
        size=5
    )
    
    for i, hit in enumerate(results['hits']['hits'], 1):
        src = hit['_source']
        source = src.get('source', 'unknown').split('/')[-1]  # Get filename
        name = src.get('Name') or src.get('ProductName') or 'N/A'
        brand = src.get('Brand', '')
        details_snippet = str(src.get('Details', ''))[:60] if src.get('Details') else ''
        
        print(f"  {i}. [{source}] {name}")
        if brand:
            print(f"     Brand: {brand}")
        print(f"     Details: {details_snippet}...\n")
    
    print()

print("\n=== SAMPLE DOCUMENTS TO VERIFY NAME FIELD IS POPULATED ===")
results = es.search(
    index=index,
    body={
        'query': {'match_all': {}},
        '_source': ['source', 'Name', 'ProductName', 'Brand']
    },
    size=3
)

for hit in results['hits']['hits']:
    src = hit['_source']
    source = src.get('source', 'unknown').split('/')[-1]
    name = src.get('Name') or src.get('ProductName') or 'MISSING!'
    print(f"[{source}] Name: {name}")

print("\nDone! If search results show actual mobiles for 'mobile' queries,")
print("and laptops for 'laptop' queries, the fix is working.")
