#!/usr/bin/env python3
"""Check what's actually in the index and test search."""

from app_backend import load_settings, get_es_client

settings = load_settings()
es = get_es_client(settings)
index = settings['app']['index_name']

# Get total doc count
info = es.count(index=index)
total = info['count']
print(f"Total documents: {total}\n")

# Get a sample document to see what fields are present
print("=== SAMPLE DOCUMENT ===")
results = es.search(index=index, body={'query': {'match_all': {}}}, size=1)
if results['hits']['hits']:
    doc = results['hits']['hits'][0]['_source']
    print(f"Fields in document: {list(doc.keys())}")
    print(f"\nSample values:")
    for key in list(doc.keys())[:5]:
        val = str(doc[key])[:80]
        print(f"  {key}: {val}")
    
    # Check if DescriptionVector is there
    if 'DescriptionVector' in doc:
        print(f"\n✓ DescriptionVector field EXISTS (length: {len(doc['DescriptionVector'])})")
    else:
        print(f"\n✗ DescriptionVector field NOT FOUND")
        print(f"  Available fields: {list(doc.keys())}")

# Try simple text search first
print("\n\n=== TEXT SEARCH: 'mobile' ===")
results = es.search(
    index=index,
    body={
        'query': {
            'multi_match': {
                'query': 'mobile',
                'fields': ['Description', 'Details', 'Name', 'ProductName']
            }
        }
    },
    size=3
)

for i, hit in enumerate(results['hits']['hits'], 1):
    src = hit['_source']
    source = src.get('source', 'unknown').split('/')[-1]
    name = src.get('Name') or src.get('ProductName') or 'N/A'
    print(f"{i}. [{source}] {name}")

print("\n=== TEXT SEARCH: 'laptop' ===")
results = es.search(
    index=index,
    body={
        'query': {
            'multi_match': {
                'query': 'laptop',
                'fields': ['Description', 'Details', 'Name', 'ProductName']
            }
        }
    },
    size=3
)

for i, hit in enumerate(results['hits']['hits'], 1):
    src = hit['_source']
    source = src.get('source', 'unknown').split('/')[-1]
    name = src.get('Name') or src.get('ProductName') or 'N/A'
    print(f"{i}. [{source}] {name}")
