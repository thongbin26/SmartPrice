import os
import re
import time
import csv
import html
import requests

HEADERS = {"User-Agent": "Mozilla/5.0"}
URL_MUC_LUC = "https://www.thegioididong.com/newsitemap/sitemap-product"
NAM = ("2024-","2025-","2026-")
CRAWLER_DELAY = 5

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
    tat_ca_file_con = get_loc(muc_luc)
    file_con_can_lay = [
        u for u in tat_ca_file_con
        if any(f"sitemap-product-{nam}" in u for nam in NAM)]
    print ("Tong file con:",len(tat_ca_file_con),"can doc: ",len(file_con_can_lay))

    # 2. doc tung file con, giu lai link dien thoat 
    link_dtdd = []
    for i, url_con in enumerate(file_con_can_lay, start = 1):
        print(f"--- {i}/{len(file_con_can_lay)}")
        xml = download_text(url_con)
        if xml is None:
            continue
        for link, lastmod in get_url_and_lastmod(xml):
            if "/dtdd" in link:
                link_dtdd.append((link, lastmod, url_con))
                print(f"--- {link} --- {lastmod} --- {url_con}")

    #3. luu vao file csv(co ngay go trong ten, khong ghi de ban cu)
    os.makedirs("data/raw/thegioididong",exist_ok=True)
    ten_file = f"data/raw/thegioididong/dtdd_url_2026-12-04.csv"
    with open(ten_file,"w",newline = "", encoding = "utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["url","lastmod","nguon_sitemap"])
        w.writerows(link_dtdd)

    print("Tong so link /dtdd/: ",len(link_dtdd))
    print("Da luu vao file: ",ten_file)

if __name__=="__main__":
    main()

