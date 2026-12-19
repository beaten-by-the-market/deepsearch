# %% [markdown]
# # 5-14 코스피 상장사 연간 손익 엑셀
#
# **질문 예시** · “코스피 상장사 전부의 2025년 연결·별도 매출액, 영업이익, 세전이익, 순이익을 엑셀로 줘.”
#
# 상장사 목록을 한 번 받은 뒤 전체 종목코드를 연결·별도 손익계산서 호출에 각각 넘깁니다. 조회는 정상 응답 기준 총 3회입니다.

# %%
from importlib.util import find_spec
from pathlib import Path

if IN_COLAB and find_spec("openpyxl") is None:
    get_ipython().run_line_magic("pip", "-q install 'openpyxl>=3.1'")

MARKET = "KOSPI"
FY = 2025
OUT = Path(f"{MARKET}_{FY}_IFRS_손익.xlsx")

# %% [markdown]
# ## 1. 상장사별 대표 종목코드 정하기
#
# `GetStockSymbols()`에서 해당 시장의 일반법인·공기업을 고릅니다. 법인번호, 사업자번호, 종목코드 순으로 회사 식별자를 잡고,
# 한 회사의 여러 종목 중 코드 끝이 `0`인 종목을 우선합니다. 상장사 범위는 실행 시점 기준입니다.

# %%
stocks = ds_df("GetStockSymbols()")
listed = stocks.loc[
    stocks["market"].eq(MARKET) & stocks["company_type_l1"].astype(str).isin(["1", "2"])
].copy()
if listed.empty:
    raise ValueError(f"{MARKET} 시장의 상장사를 찾지 못했습니다.")

listed["issuer"] = listed["company_rid"].replace("", pd.NA).fillna(
    listed["business_rid"].replace("", pd.NA)
).fillna(listed["symbol"])
listed["common_first"] = listed["symbol"].str.endswith("0")
companies = (
    listed.sort_values(["common_first", "symbol"], ascending=[False, True])
    .drop_duplicates("issuer")
    .sort_values("symbol")[["symbol", "entity_name"]]
    .rename(columns={"entity_name": "회사명"})
)
companies["종목코드"] = companies["symbol"].str.removeprefix("KRX:")
print(f"{MARKET} 상장사 {len(companies):,}개 (종목 목록 기준일 {stocks['date'].max():%Y-%m-%d})")

# %% [markdown]
# ## 2. 연결·별도 손익계산서에서 네 계정 가져오기
#
# `GetFinancialStatements`에 회사 목록과 `report_ids="Income"`, `is_annual=True`를 지정합니다.
# 연결은 `consolidated=True`, 별도는 `consolidated=False`입니다. 조회 연도에 결산일이 여러 개면 기준별 최신 결산일의 계정을 사용합니다.
#
# | 엑셀 열 | 응답의 계정 코드와 이름 |
# |---|---|
# | 매출액 | `1000` 수익·영업수익·경과보험료 등 |
# | 영업이익 | `5000` 또는 `6000`의 영업이익(손실) |
# | 세전이익 | `8000` 법인세비용차감전계속영업이익(손실) |
# | 순이익 | `8200`·`8290` 총당기순이익, `9000`·`8200` 당기순이익(손실) |
#
# 순이익은 해당 재무제표의 당기순이익 전체입니다. 업종마다 같은 코드가 다른 계정을 가리킬 수 있어 코드와 이름을 함께 확인합니다.

# %%
ACCOUNT_RULES = {
    "매출액": {"1000": ("수익", "매출", "매출액", "영업수익", "경과보험료", "보험수익")},
    "영업이익": {"5000": ("영업이익(손실)",), "6000": ("영업이익(손실)",)},
    "세전이익": {"8000": ("법인세비용차감전계속영업이익(손실)",)},
    "순이익": {
        "8200": ("총당기순이익", "총당기순이익(손실)", "당기순이익(손실)"),
        "8290": ("총당기순이익", "총당기순이익(손실)"),
        "9000": ("당기순이익(손실)",),
    },
}
metrics = list(ACCOUNT_RULES)
summary_columns = ["종목코드", "회사명", "결산일", *metrics]
account_columns = ["구분", "종목코드", "회사명", "결산일", "항목", "재무제표코드", "계정코드", "계정명", "금액"]
account_map = pd.DataFrame(
    [(account_id, name, metric) for metric, rules in ACCOUNT_RULES.items()
     for account_id, names in rules.items() for name in names],
    columns=["account_id", "name_ko", "항목"],
)
symbols = ", ".join(companies["symbol"])


def fetch_income(basis, consolidated):
    query = (
        f'GetFinancialStatements([{symbols}], report_type="IFRS", consolidated={consolidated}, '
        f'is_annual=True, report_ids="Income", date_from={FY}-01-01, date_to={FY}-12-31)'
    )
    income = ds_df(query)
    if income.empty:
        summary = companies.reindex(columns=summary_columns)
        return summary, pd.DataFrame(columns=account_columns)

    closing_dates = income.groupby("symbol")["date"].max().rename("결산일")
    latest = income[income["date"].eq(income["symbol"].map(closing_dates))].copy()
    latest["account_id"] = latest["account_id"].astype(str)
    matched = latest.merge(account_map, on=["account_id", "name_ko"], validate="many_to_one")
    matched = matched.dropna(subset=["value"])
    values = (
        matched[["symbol", "항목", "value"]].drop_duplicates()
        .pivot(index="symbol", columns="항목", values="value")
        .reindex(columns=metrics)
    )
    summary = companies.join(closing_dates, on="symbol").join(values, on="symbol")[summary_columns]
    accounts = (
        companies.merge(matched, on="symbol", validate="one_to_many")
        .assign(구분=basis)
        .rename(columns={"date": "결산일", "report_id": "재무제표코드", "account_id": "계정코드",
                         "name_ko": "계정명", "value": "금액"})[account_columns]
    )
    return summary, accounts


consolidated, consolidated_accounts = fetch_income("연결", True)
separate, separate_accounts = fetch_income("별도", False)
counts = pd.DataFrame({"연결": consolidated[metrics].count(), "별도": separate[metrics].count()}).T
counts.insert(0, "전체 회사", len(companies))
counts.insert(1, "결산일 확인", [consolidated["결산일"].count(), separate["결산일"].count()])
counts

# %%
sample_codes = ["005930", "000660", "005380"]
sample = pd.concat({"연결": consolidated, "별도": separate}, names=["구분"])
sample.loc[sample["종목코드"].isin(sample_codes)].reset_index(level="구분")

# %% [markdown]
# ## 3. 엑셀 저장 및 다운로드
#
# `연결`·`별도` 시트에는 상장사별로 한 행씩, `계정근거` 시트에는 사용한 원본 계정 코드와 이름을 저장합니다.
# 금액 단위는 원입니다. 원본 값이 없으면 해당 칸을 비워 두고 실제 값이 0이면 숫자 0으로 저장합니다.

# %%
account_details = pd.concat([consolidated_accounts, separate_accounts], ignore_index=True)
with pd.ExcelWriter(OUT, engine="openpyxl") as writer:
    for sheet_name, frame in {"연결": consolidated, "별도": separate, "계정근거": account_details}.items():
        frame.to_excel(writer, sheet_name=sheet_name, index=False)
        sheet = writer.sheets[sheet_name]
        sheet.freeze_panes = "C2" if sheet_name != "계정근거" else "D2"
        sheet.auto_filter.ref = sheet.dimensions
        for cells in sheet.columns:
            heading = cells[0].value
            if heading in [*metrics, "금액"]:
                width, number_format = 22, "#,##0;[Red](#,##0);0"
            elif heading == "결산일":
                width, number_format = 14, "yyyy-mm-dd"
            else:
                width = {"회사명": 26, "계정명": 40}.get(heading, 14)
                number_format = None
            sheet.column_dimensions[cells[0].column_letter].width = width
            if number_format:
                for cell in cells[1:]:
                    cell.number_format = number_format

print(f"저장: {OUT.name}")
if IN_COLAB:
    from google.colab import files
    files.download(str(OUT))
