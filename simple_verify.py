#!/usr/bin/env python3
"""Simple text search verification."""

from app_backend import load_settings, get_es_client

settings = load_settings()
es = get_es_client(settings)
index = settings['app']['index_name']

print("=" * 70)
print("TEXT SEARCH VERIFICATION (No Vector Search)")
print("=" * 70)

# Search for "mobile"
print("\n=== SEARCH: 'mobile' (Top 10 results) ===\n")
results = es.search(
    index=index,
    body={
        'query': {
            'multi_match': {
                'query': 'mobile',
                'fields': ['Name', 'ProductName']
            }
        }
    },
    size=10
)

mobile_by_source = {}
for i, hit in enumerate(results['hits']['hits'], 1):
    src = hit['_source']
    source = src.get('source', 'unknown').replace('/', '_')
    name = src.get('Name') or src.get('ProductName') or 'N/A'
    mobile_by_source[source] = mobile_by_source.get(source, 0) + 1
    print(f"{i:2}. [{source:30}] {name[:50]}")

print(f"\nDistribution: {mobile_by_source}")

# Search for "laptop"
print("\n=== SEARCH: 'laptop' (Top 10 results) ===\n")
results = es.search(
    index=index,
    body={
        'query': {
            'multi_match': {
                'query': 'laptop',
                'fields': ['Name', 'ProductName']
            }
        }
    },
    size=10
)

laptop_by_source = {}
for i, hit in enumerate(results['hits']['hits'], 1):
    src = hit['_source']
    source = src.get('source', 'unknown').replace('/', '_')
    name = src.get('Name') or src.get('ProductName') or 'N/A'
    laptop_by_source[source] = laptop_by_source.get(source, 0) + 1
    print(f"{i:2}. [{source:30}] {name[:50]}")

print(f"\nDistribution: {laptop_by_source}")

# Summary
print("\n" + "=" * 70)
print("SUMMARY")
print("=" * 70)
print(f"\nMobile searches returned:")
for source, count in mobile_by_source.items():
    pct = (count / 10) * 100
    print(f"  {source}: {count}/10 ({pct:.0f}%)")

print(f"\nLaptop searches returned:")
for source, count in laptop_by_source.items():
    pct = (count / 10) * 100
    print(f"  {source}: {count}/10 ({pct:.0f}%)")

if mobile_by_source.get('flipkart_mobiles.csv', 0) >= 7:
    print("\n✓ MOBILE SEARCH QUALITY: GOOD (mostly mobiles)")
else:
    print("\n✗ MOBILE SEARCH QUALITY: POOR (mixed results)")

if laptop_by_source.get('flipkart_laptops.csv', 0) >= 7:
    print("✓ LAPTOP SEARCH QUALITY: GOOD (mostly laptops)")
else:
    print("✗ LAPTOP SEARCH QUALITY: POOR (mixed results)")
