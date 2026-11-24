import ssl
import certifi

# Use certifi's certificate list instead of the Windows certificate store.
# Needed on laptops where a damaged certificate in the Windows store
# makes Python's SSL setup fail ("nested asn1 error").
ssl._create_default_https_context = lambda: ssl.create_default_context(cafile=certifi.where())