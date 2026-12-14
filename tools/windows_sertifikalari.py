"""Windows sertifika deposundaki guvenilen sertifikalari (sirket SSL denetim sertifikasi dahil)
tek bir PEM dosyasina yazar. pip bu dosyayla calisinca sirket aginda 'CERTIFICATE_VERIFY_FAILED'
hatasi vermez. Dogrulama kapatilmaz; sadece Windows'un zaten guvendigi sertifikalar kullanilir.

  python tools\\windows_sertifikalari.py cikti.pem
"""
import ssl
import sys

SERVER_AUTH = "1.3.6.1.5.5.7.3.1"


def main(out: str) -> int:
    if not hasattr(ssl, "enum_certificates"):
        print("Bu arac sadece Windows'ta calisir.")
        return 1
    pems, seen = [], set()
    for store in ("ROOT", "CA"):
        for cert, enc, trust in ssl.enum_certificates(store):
            if enc != "x509_asn" or cert in seen:
                continue
            if trust is not True and SERVER_AUTH not in trust:
                continue
            seen.add(cert)
            pems.append(ssl.DER_cert_to_PEM_cert(cert))
    with open(out, "w", encoding="ascii") as f:
        f.write("".join(pems))
    print(f"{len(pems)} sertifika yazildi: {out}")
    return 0 if pems else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "sertifikalar.pem"))
