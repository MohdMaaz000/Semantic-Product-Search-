#!/usr/bin/env python3
"""Comprehensive verification that search quality is improved."""

from app_backend import load_settings, get_es_client
from sentence_transformers import SentenceTransformer

settings = load_settings()
es = get_es_client(settings)
index = settings['app']['index_name']
model = SentenceTransformer(settings['app']['model_name'])

print("=" * 70)
print("SEARCH QUALITY VERIFICATION")
print("=" * 70)

# Get doc counts by source
results = es.search(
    index=index,
    body={
        'aggs': {
            'by_source': {
                'terms': {'field': 'source.keyword' if 'source.keyword' in str(es.indices.get_mapping(index=index)) else 'source', 'size': 10}
            }
        }
    },
    size=0
)

print("\nDocument Distribution:")
if 'aggregations' in results:
    for bucket in results['aggregations']['by_source']['buckets']:
        print(f"  {bucket['key']}: {bucket['doc_count']} docs")
else:
    print("  Could not retrieve aggregations (field mapping issue)")

# Function to search and display
def search_and_display(query_text, source_filter=None):
    print(f"\n{'='*70}")
    print(f"SEARCH: '{query_text}'" + (f" (source: {source_filter})" if source_filter else ""))
    print(f"{'='*70}")
    
    # Get vector
    query_vector = model.encode(query_text).tolist()
    
    # Build search body
    search_body = {
        '_source': ['Name', 'ProductName', 'source', 'Brand'],
    }
    
    if source_filter:
        search_body['query'] = {
            'bool': {
                'filter': [
                    {'term': {'source': source_filter}},
                ],
                'must': [
                    {
                        'knn': {
                            'DescriptionVector': {
                                'vector': query_vector,
                                'k': 5
                            }
                        }
                    }
                ]
            }
        }
    else:
        search_body['query'] = {
            'knn': {
                'DescriptionVector': {
                    'vector': query_vector,
                    'k': 10
                }
            }
        }
    
    try:
        results = es.search(index=index, body=search_body, size=10)
        
        for i, hit in enumerate(results['hits']['hits'], 1):
            src = hit['_source']
            source_name = src.get('source', 'unknown').replace('/', '_')
            name = src.get('Name') or src.get('ProductName') or 'N/A'
            score = hit.get('_score', 0)
            print(f"{i}. [score: {score:.2f}] [{source_name}] {name[:60]}")
    except Exception as e:
        # Try alternative search if KNN doesn't work
        print(f"Note: KNN search failed ({str(e)[:50]}), trying text search...")
        search_body = {
            '_source': ['Name', 'ProductName', 'source'],
            'query': {
                'match': {
                    'Name': {
                        'query': query_text,
                        'boost': 2
                    }
                }
            }
        }
        
        results = es.search(index=index, body=search_body, size=10)
        for i, hit in enumerate(results['hits']['hits'], 1):
            src = hit['_source']
            source_name = src.get('source', 'unknown').replace('/', '_')
            name = src.get('Name') or src.get('ProductName') or 'N/A'
            score = hit.get('_score', 0)
            print(f"{i}. [score: {score:.2f}] [{source_name}] {name[:60]}")

# Test searches
search_and_display("mobile phone", "flipkart_mobiles.csv")
search_and_display("mobile phone")  # All sources
search_and_display("laptop computer", "flipkart_laptops.csv")
search_and_display("laptop computer")  # All sources

print("\n" + "="*70)
print("VERIFICATION COMPLETE")
print("="*70)
print("\nExpected Results:")
print("  • 'mobile phone' for flipkart_mobiles.csv → should show mobiles")
print("  • 'mobile phone' overall → should mostly show flipkart_mobiles")
print("  • 'laptop computer' for flipkart_laptops.csv → should show laptops")
print("  • 'laptop computer' overall → should mostly show flipkart_laptops")
print("\nIf results match expectations, search quality is FIXED! ✓")
