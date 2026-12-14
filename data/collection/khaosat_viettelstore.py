import os
import re
import time
import csv
import html
import requests
from bs4 import BeautifulSoup

HEADERS = {"User-Agent": "Mozilla/5.0"}
URL_MUC_LUC = "https://viettelstore.vn/sitemap.xml"
NAM = ("2025-","2026-")
CRAWLER_DELAY = 4

def download_text(url):
    """tai 1 url, tra ve noi dung text(none neu loi). Luon nghi 5 giay truoc khi tai"""
    time.sleep(CRAWLER_DELAY)
    try:
        resp = requests.get(url,headers = HEADERS, timeout = 30)
    except requests.RequestException as loi:
        print("LOI MANG: ",loi,url)
        return None
    print(resp.status_code,url)
    if(resp.status_code != 200):
        return None
    return resp.text

def get_loc(xml):
    """lay tat ca noi dung trong the <loc>...</loc>"""
    return [html.unescape(u) for u in re.findall(r"<loc>(.*?)</loc>",xml)]

def get_url_and_lastmod(xml):
    """Voi file con: tra ve danh sach(link, lastmod)"""

    cac_khoi = re.findall(r"<url>(.*?)</url>",xml,flags = re.DOTALL)
    ketqua = []
    for khoi in cac_khoi:
        loc = re.search(r"<loc>(.*?)</loc>",khoi)
        mod = re.search(r"<lastmod>(.*?)</lastmod>",khoi)
        if loc:
            ketqua.append((html.unescape(loc.group(1)),mod.group(1) if mod else ""))
    return ketqua

def main():
    #1. doc muc luc, giu lai cac file con cua cac nam can lay
    muc_luc = download_text(URL_MUC_LUC)
    if muc_luc is None:
        print("Khong tai duoc muc luc -> ghi vao log")
        return
    
   
    link_dtdd = []
    seen_links = set()
    for link, lastmod in get_url_and_lastmod(muc_luc):
        if "/dien-thoai/" in link and link.endswith(".html") and "/phu-kien/" not in link:
            if link not in seen_links:
                seen_links.add(link)
                link_dtdd.append((link, lastmod, URL_MUC_LUC))


    #3. luu vao file csv(co ngay go trong ten, khong ghi de ban cu)
    os.makedirs("data/raw/viettelstore",exist_ok=True)
    ten_file = f"data/raw/viettelstore/viettel_url_2026-12-14.csv"
    with open(ten_file,"w",newline = "", encoding = "utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["url","lastmod","nguon_sitemap"])
        w.writerows(link_dtdd)

    print("Tong so link dien thoai Viettel store: ",len(link_dtdd))
    print("Da luu vao file: ",ten_file)

if __name__=="__main__":
    main()

