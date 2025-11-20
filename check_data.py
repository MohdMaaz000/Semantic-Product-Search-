import pandas as pd

df_laptops = pd.read_csv('data/flipkart_laptops.csv', encoding='latin1', nrows=1)
df_mobiles = pd.read_csv('data/flipkart_mobiles.csv', encoding='latin1', nrows=1)

print("=== Flipkart Laptops (row 1) ===")
print(f"Name: {df_laptops['Name'].values[0][:60]}")
print(f"Details: {str(df_laptops['Details'].values[0])[:120]}\n")

print("=== Flipkart Mobiles (row 1) ===")
print(f"Name: {df_mobiles['Name'].values[0][:60]}")
print(f"Details: {str(df_mobiles['Details'].values[0])[:120]}")
