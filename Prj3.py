import json
import re
import time
from datetime import datetime, date, timedelta, timezone

import requests
import streamlit as st
from bs4 import BeautifulSoup, Tag

from streamlit.components.v2 import component


PLACES = {
    "학생회관식당": ("학생회관 63동 1층", "02-880-5543", "11453897000085947560"),
    "자하연식당 3층": ("농협 109동 3층", "02-880-7889", "1539401344553131153"),
    "자하연식당 2층": ("농협 109동 2층", "02-880-7888", "1539401344553131153"),
    "예술계식당": ("예술복합연구동 74동 1층", "02-876-1006", "13343885051560576179"),
    "두레미담": ("전망대 75-1동 5층", "02-880-9358", "3224863092530776605"),
    "동원관식당": ("동원생활관 113동 2층", "02-880-8697", "15677269795133817730"),
    "기숙사식당": ("관악생활관 919동 1층", "02-881-9072", "14550398412933537370"),
    "3식당": ("전망대 75-1동 3층", "02-880-5545", "4752349827144108393"),
    "301동식당": ("제1공학관 301동 지하 1층", "02-889-8955", "10502567648374023988"),
}
URL = "https://snuco.snu.ac.kr/foodmenu/"
KOREA = timezone(timedelta(hours=9))

UPDATE_DAYS = 30  # 과거 자료 수집 일수

type Foodstore = tuple[str, str, int, bool, str]  # 저장용 식단 자료형
type Menustore = list[Foodstore]  # 저장용 메뉴 자료형
type Fooddict = dict[tuple[str, str], Food]  # (장소, 이름)을 키로 식단을 찾을 수 있는 자료형

storage = component("meal_storage", js="""
export default function ({data, setStateValue}) {
    const key = "snu.meals.v1"
    try {
        const saved = localStorage.getItem(key) || ""
        if (data.action === "read") {
            setStateValue("loaded", saved)
        }
        if (data.action === "write" && saved !== data.text) {
            if (saved !== data.previous) {
                setStateValue("warning", "다른 탭에서 기록이 바뀌었어요. 이 탭을 새로고침해 주세요.")
                return
            }
            localStorage.setItem(key, data.text)
        }
    } catch (error) {
        setStateValue("warning", "브라우저 저장소에 접근하지 못했어요. 저장 권한과 용량을 확인해 주세요.")
    }
}
""")

state = st.session_state


class Food:
    """
    '식단'은 어떤 장소에서 어떤 이름으로 판매되는 음식이다.

    변수:
        place: str / 제공 장소
        name: str / 이름
        price: int / 가격
        star: bool / 즐겨찾기
        alias: str / 별명
        menu: Menu / 소속 메뉴
    """
    def __init__(self, place: str, name: str, price: int, star: bool=False, alias: str=""):
        self.place = place
        self.name = name
        self.price = price
        self.star = star
        self.alias = alias
        self.menu = Menu(self)

    def get(self) -> Foodstore:
        """
        자신의 정보를 저장에 필요한 형태로 전달한다.

        출력
            get: Foodstore / 저장용 식단 정보
        """
        return (self.place, self.name, self.price, self.star, self.alias)

class Menu:
    """
    '메뉴'는 비슷한 식단들의 묶음이다. 모든 식단은 유일하게 메뉴에 들어가 있다. 독립적인 변수는 없고, 모든 것이 식단으로 결정된다.

    변수:
        foods: list[Food / 식단] / 유사 식단 목록
    """
    def __init__(self, food: Food):
        self.foods = [food]

    def title(self) -> str:
        """
        대표 이름을 가져온다. 추가된 순서대로 만약 별명이 있으면 그걸로 하고, 없으면 첫 번째 메뉴명으로 한다.

        출력
            title: str / 대표 이름
        """
        for food in self.foods:
            if food.alias:
                return food.alias
        return self.foods[0].name

    def favorite(self) -> bool:
        """
        즐겨찾기 여부를 설정한다. 내부에 즐겨찾기가 있는 식단이 있으면 즐겨찾기한다.

        출력
            favorite: bool / 즐겨찾기
        """
        return any(food.star for food in self.foods)

    def merge(self, other: Menu):
        """
        메뉴를 통합한다.

        입력
            other: Menu / 대상 메뉴
        """
        for food in other.foods:
            food.menu = self
            self.foods.append(food)
        other.foods.clear()

    def separate(self, food: Food):
        """
        식단을 메뉴에서 제외한다.

        입력
            food: Food / 대상 식단
        """
        self.foods.remove(food)
        food.menu = Menu(food)


def main():
    """
    메인 화면을 제어한다.
    """
    st.set_page_config(page_title="학식 뷰어", layout="centered")
    st.title("학식 뷰어")
    foods, today = check_data()
    st.space(20)
    page = st.sidebar.radio("검색 대상", ["메뉴", "식당"])
    if page == "식당":
        page_restaurant()
    elif page == "메뉴":
        page_menu(foods, today)

    if st.sidebar.button("사용법 보기", key="meal_guide"):
        show_guide()


def check_data() -> tuple[Fooddict, date]:
    """
    학식 데이터를 확인하고 필요할 시 갱신한다.
    
    출력
        check_data: tuple[Fooddict / 식단 목록, date / 오늘 날짜] / 정보
    """
    foods = sync_book()
    today = datetime.now(KOREA).date()

    if state.today != today.isoformat() or time.time() - state.checked >= 86400:
        update(foods, today)
        save(foods)

    if state.problem:
        st.warning(state.problem)
        if st.button("다시 확인"):
            state.checked = 0
            st.rerun()
    
    st.sidebar.caption(f"식당 {len(PLACES):,}곳 · 식단 {len(foods):,}개")
    return foods, today


def sync_book() -> Fooddict:
    """
    브라우저에 들어올 때 브라우저로부터 정보를 받고, 변경된 내용을 브라우저에 저장한다.
    
    출력
        sync_book: Fooddict / 식단 목록
    """
    action = {"action": "idle"}
    if "text" not in state:
        action = {"action": "read"}
    elif "previous" in state:
        action = {"action": "write", "text": state.text, "previous": state.pop("previous")}

    reply = storage(data=action, key="my_book", on_loaded_change=lambda: None,
                    on_warning_change=lambda: None)
    if reply.warning:
        st.error(reply.warning)
        st.stop()
    if "text" not in state:
        if reply.loaded is None:
            st.caption("식단을 받아오는 중이에요.")
            st.stop()
        state.text = reply.loaded
        state.schedule = {}
        state.checked = 0
        state.today = ""

    book = json.loads(state.text) if state.text else {"last": "", "groups": []}
    state.last = book["last"]
    return restore(book["groups"])

def restore(menus: list[Menustore]) -> Fooddict:
    """
    저장된 정보로부터 식단들을 추출한다.

    입력
        menus: list[Menustore / 저장용 메뉴] / 저장용 메뉴 목록
    출력
        restore: Fooddict / 식단 목록
    """
    foods = {}
    for menu in menus:
        first_inf = menu[0]
        first = Food(*first_inf)
        foods[(first.place, first.name)] = first
        for food_inf in menu[1:]:
            next = Food(*food_inf)
            first.menu.merge(next.menu)
            foods[(next.place, next.name)] = next
    return foods


def update(foods: Fooddict, today: date):
    """
    저장된 식단표를 업데이트한다.

    입력
        foods: Fooddict / 식단 목록
        today: date / 오늘 날짜
    """
    if state.last:
        start = datetime.fromisoformat(state.last).date() + timedelta(days=1)
    else:
        start = today - timedelta(days=UPDATE_DAYS)
    end = today + timedelta(days=10)
    total = (end - start).days + 1
    bar = st.progress(0, text="식단 업데이트 중...")
    state.problem = ""
    for i in range(total):
        current_date = start + timedelta(days=i)
        day = current_date.isoformat()
        bar.progress(i/total, text=f"{i}/{total}일 확인 완료")
        try:
            if current_date < today:
                provides = past(day)
                state.last = day
            else:
                provides = upcoming(day)
                state.schedule[day] = provides
        except:
            state.problem = "식단표를 확인하지 못했어요."
            break

        for place, name, price, meal in provides:
            add_food(foods, place, name, price)
    
    bar.empty()
    state.checked = time.time()
    state.today = today.isoformat()

@st.cache_data(show_spinner="과거의 학식을 먹어보고 있어요")
def past(day: str) -> list[tuple[str, str, int, str]]:
    """
    과거의 식단들을 서버에서 가져오고, 없으면 읽어서 서버에 저장한다.

    입력
        day: str / 날짜
    출력
        past: list[tuple[str / 장소, str / 이름, int / 가격, str / 시간대] / 제공 식단] / 제공 식단들
    """
    return crawl(day)

@st.cache_data(show_spinner="미래의 학식을 구경하고 있어요", ttl=86400)
def upcoming(day: str) -> list[tuple[str, str, int, str]]:
    """
    미래의 식단들을 서버에서 가져오고, 없으면 읽어서 서버에 하루 저장한다.

    입력
        day: str / 날짜
    출력
        past: list[tuple[str / 장소, str / 이름, int / 가격, str / 시간대] / 제공 식단] / 제공 식단들
    """
    return crawl(day)

def crawl(day: str) -> list[tuple[str, str, int, str]]:
    """
    생협 식단표를 읽는다.

    입력
        day: str / 날짜
    출력
        crawl: list[tuple[str / 장소, str / 이름, int / 가격, str / 시간대] / 제공 식단] / 제공 식단들
    """
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36 Edg/157.0.0.0"
    }
    response = requests.get(URL, params={"date": day}, headers=headers)
    time.sleep(1)
    if response.ok:
        soup = BeautifulSoup(response.text, "html.parser")
        return read_table(soup)
    raise PermissionError("Error: 페이지 접속 실패")

def read_table(soup: BeautifulSoup) -> list[tuple[str, str, int, str]]:
    """
    생협 식단표에서 식단들 정보를 추출한다.

    입력
        soup: BeautifulSoup / 식단표 Soup 정보
    출력
        read_table: list[tuple[str / 장소, str / 이름, int / 가격, str / 시간대] / 제공 식단] / 제공 식단들
    """
    provides = []
    table = soup.find("table", class_="menu-table")
    for tr in table.tbody.find_all("tr"):
        cells = tr.find_all("td")
        place = cells[0].get_text().split("(")[0].strip()
        if place not in PLACES:
            continue
        for i, meal in enumerate(["아침", "점심", "저녁"]):
            for name, price in read_cell(cells[i+1]):
                provides.append((place, name, price, meal))
    order = {"아침": 0, "점심": 1, "저녁": 2}
    provides.sort(key=lambda x: order[x[3]])
    return provides

def read_cell(cell: Tag) -> list[tuple[str, int]]:
    """
    생협 식단표에서 한 식단 셀을 읽어 식단들 정보를 추출한다.

    입력
        cell: Tag / 셀 하나의 Soup 정보
    출력
        read_cell: list[tuple[str / 이름, int / 가격] / 식단 정보] / 식단들 정보
    """
    for br in cell.find_all("br"):
        br.replace_with("\n")

    items = []
    for line in cell.get_text().splitlines():
        line = line.strip()
        line = re.sub(r"^<.+?>", "", line)
        for name, a, b in re.findall(r"^(.+?) : (\d+),(\d{3})원", line):
            items.append((name, int(a+b)))
    return items

def add_food(foods: Fooddict, place: str, name: str, price: int):
    """
    새로운 식단을 식단 목록과 대조하고 없으면 추가한다.

    입력
        foods: Fooddict / 식단 목록
        place: str / 장소
        name: str / 이름
        price: int / 가격
    """
    key = (place, name)
    if key not in foods:
        foods[key] = Food(place, name, price)


def save(foods: Fooddict):
    """
    변경 사항을 기존과 대조하고 브라우저를 새로고침한다.
    
    입력
        foods: Fooddict / 식단 목록
    """
    groups = []
    for food in foods.values():
        if food == food.menu.foods[0]:
            groups.append([item.get() for item in food.menu.foods])
    text = json.dumps({"last": state.last, "groups": groups}, ensure_ascii=False)
    if text != state.text:
        state.previous = state.text
        state.text = text
    st.rerun()


def page_restaurant():
    """
    식당 선택 화면을 구성한다.
    """
    word = st.text_input("식당 검색", placeholder="검색할 식당을 입력해주세요.")
    st.space(15)
    places = [p for p in PLACES if word in p + PLACES[p][0]]
    if places:
        place = st.selectbox("식당 선택", places)
        st.space(20)
        if place:
            restaurant(place)
    else:
        st.info("검색된 식당이 없어요.")

def restaurant(place: str):
    """
    식당 정보를 제공한다.

    입력
        place: str / 장소
    """
    name, call, cid = PLACES[place]
    st.subheader(place)
    st.write(f"{name}, {call}")
    st.iframe(f"https://www.google.com/maps?cid={cid}&z=17&hl=ko&output=embed", height=235, alt=f"{place} 위치")


def page_menu(foods: Fooddict, today: date):
    """
    메뉴 선택 화면을 구성한다.

    입력
        foods: Fooddict / 식단 목록
        today: date / 오늘 날짜
    """
    word = st.text_input("메뉴 검색", placeholder="검색할 메뉴를 입력해주세요.")
    only_stars = st.checkbox("즐겨찾기만 보기")
    st.space(5)

    menus = search(foods, word, only_stars)
    if menus:
        menu = choose(menus, word, "menu_choice")
        st.space(20)
        detail(foods, menu, today)
    else:
        st.info("일치하는 메뉴가 없어요.")

def search(foods: Fooddict, word: str, only_stars: bool=False) -> list[Menu]:
    """
    메뉴를 검색한다. 정확히는 식단 이름(혹은 별명)을 검색하고, 그에 해당하는 메뉴를 보여준다.

    입력
        foods: Fooddict / 식단 목록
        word: str / 검색어
        only_stars: bool / 즐겨찾기만 검색
    출력
        search: list[Menu] / 검색된 메뉴 목록
    """
    result = []
    for food in foods.values():
        match = word in food.name or word in food.alias
        if match and food.menu not in result:
            if not only_stars or food.menu.favorite():
                result.append(food.menu)
    return result


def choose(menus: list[Menu], word: str, key: str) -> Menu:
    """
    검색된 메뉴들의 선택 상자를 만든다.

    입력
        menus: list[Menu / 메뉴] / 검색된 메뉴 목록
        word: str / 검색어
        key: str / 버튼 식별자
    출력
        choose: Menu / 선택된 메뉴
    """
    options = {}
    labels = {}

    for i, menu in enumerate(menus):
        first = menu.foods[0]
        k = (first.place, first.name)
        options[k] = menu
        labels[k] = f"{i+1}. {label(menu, word)}"

    selected = state.get(key)
    if selected in options:
        state[key] = selected
    
    choice = st.selectbox("메뉴 선택", list(options.keys()), format_func=lambda k: labels[k], key=key)
    return options[choice]

def label(menu: Menu, word: str) -> str:
    """
    검색에 표시할 메뉴의 소개를 만든다.

    입력
        menu: Menu / 메뉴
        word: str / 검색어
    출력
       label: str / 메뉴 소개
    """
    text = menu.title()
    count = len(menu.foods)
    name = ""

    for food in menu.foods:
        if food.name == text:
            continue
        if not name:
            name = food.name
        if word in food.name:
            name = food.name
            break

    if name:
        if count > 1:
            return f"{text} 〈{name} 외 {count-1}개〉"
        return f"{text} 〈{name}〉"

    if count > 1:
        return f"{text} 〈식단 {count}개〉"
    return text


def detail(foods: Fooddict, menu: Menu, today: date):
    """
    메뉴의 상세 정보를 화면에 표시한다.

    입력
        foods: Fooddict / 식단 목록
        menu: Menu / 메뉴
        today: date / 오늘 날짜
    """
    first = menu.foods[0]
    key = str((first.place, first.name))

    left, right = st.columns([5, 1], vertical_alignment="center")
    with left:
        st.header(menu.title())
    with right:
        star = menu.favorite()
        if st.button("★" if star else "☆", key="star_" + key, help="즐겨찾기 해제" if star else "즐겨찾기 추가"):
            for food in menu.foods:
                food.star = not star
            save(foods)

    with st.expander("나만의 별명 설정하기"):
        with st.form("alias_" + key, clear_on_submit=True):
            alias = st.text_input("새 별명", placeholder="새 별명을 지정해주세요, 비워두면 별명이 삭제됩니다.")
            if st.form_submit_button("저장"):
                for food in menu.foods:
                    food.alias = alias.strip()
                save(foods)

    show_rest(foods, menu)
    show_schedule(menu, today)

def show_rest(foods: Fooddict, menu: Menu):
    """
    메뉴를 제공하는 식당을 화면에 보여준다.

    입력
        foods: dict[tuple[str / 장소, str / 이름], Food / 식단] / 식단 목록
        menu: Menu / 메뉴
    """
    st.space(10)
    first = menu.foods[0]
    key = str((first.place, first.name))

    st.subheader("이 메뉴를 제공하는 식당")
    for i, food in enumerate(menu.foods):
        left, right = st.columns([5, 1], vertical_alignment="center")
        with left:
            food_line(food.place, food.name, food.price, "food_" + str(i))
        if len(menu.foods) > 1 and right.button("분리", key="split_" + str(i)):
            menu.separate(food)
            save(foods)

    with st.expander("나만의 메뉴 묶음 만들기"):
        word = st.text_input("합칠 메뉴 찾기", placeholder="검색할 메뉴를 입력해주세요.", key="find_" + key).strip()
        if word:
            others = [other for other in search(foods, word) if other is not menu]
            if others:
                choice = choose(others, word, "join_" + key)
                if st.button("이 메뉴에 통합", key="merge_" + key):
                    menu.merge(choice)
                    save(foods)
            else:
                st.caption("검색 결과가 없어요.")

def show_schedule(menu: Menu, today: date):
    """
    메뉴의 가까운 제공 일정을 화면에 보여준다.

    입력
        menu: Menu / 대상 메뉴
        today: date / 오늘 날짜
    """
    st.space(10)
    st.subheader("가까운 제공 일정")
    keys = [(food.place, food.name) for food in menu.foods]
    found = []
    for i in range(11):
        day = (today + timedelta(days=i)).isoformat()
        for place, name, price, meal in state.schedule.get(day, []):
            if (place, name) in keys:
                when = "오늘" if i == 0 else f"{i}일 후"
                found.append((place, name, price, f"{when}, {meal}"))

    if not found:
        st.caption("가까운 시일 내에는 만날 수 없어요.")
    if len(found) > 3 and not st.checkbox("더 보기", key="more_" + str(keys[0])):
        found = found[:3]
    for i, (place, name, price, when) in enumerate(found):
        left, right = st.columns([1, 4], vertical_alignment="center")
        with left:
            st.write(when)
        with right:
            food_line(place, name, price, "plan_" + str(i))

def food_line(place: str, name: str, price: int, key: str):
    """
    특정 식단을 화면에 보여준다.

    입력
        place: str / 장소
        name: str / 이름
        price: int / 가격
        key: str / 버튼 식별자
    """
    with st.container(horizontal=True, vertical_alignment="center"):
        if st.button(place + " ↗", key=key, type="tertiary"):
            open_rest(place)
        st.caption(f"({name}, {price:,}원)")

@st.dialog("식당 정보", width="medium")
def open_rest(place: str):
    """
    식당 정보를 팝업으로 띄운다.

    입력
        place: str / 장소
    """
    restaurant(place)


@st.dialog("학식 뷰어 매뉴얼", width="medium")
def show_guide():
    """
    사이트의 사용법을 안내하는 팝업을 연다.
    """
    with st.expander("**메뉴 검색 방법**"):
        st.markdown(
            "1. 왼쪽의 검색 대상을 메뉴로 설정해주세요.  \n"
            "2. 검색창에 원하는 메뉴 이름 일부를 입력하고 엔터를 눌러주세요.  \n"
            ":small[:gray[*Tip: **즐겨찾기만 보기**로 좋아하는 식단만 찾아보세요.*]]  \n"
            ":small[:gray[*Tip: 검색어가 없으면 모든 메뉴가 나와요. 이때 즐겨찾기를 켠다면?*]]  \n"
            "3. 아래에서 원하는 메뉴를 골라주세요.  \n"
            ":small[:gray[*Tip: **나만의 별명**으로 기억하기 쉬운 이름을 지어보세요. 원래 이름으로도 검색돼요.*]]  \n"
            ":small[:gray[*Tip: ☆를 눌러 나중에 간편하게 찾아보세요. 다시 누르면 해제돼요.*]]"
        )
    
    with st.expander("**메뉴에 나오는 정보**"):
        st.markdown(
            "1. **이 메뉴를 제공하는 식당**  \n"
            "메뉴를 제공하는 식당과 원래 이름, 가격을 볼 수 있어요.  \n"
            ":small[:gray[*Tip: 식당 이름을 눌러서 가는 방법을 알아보세요.*]]  \n"
            ":small[:gray[*Tip: 비슷한 메뉴가 있나요? **나만의 메뉴 묶음**을 만들어보세요. 분리 버튼으로 떼어낼 수 있어요.*]]  \n"
            ":small[:gray[&emsp;&emsp;*※ 되돌릴 수 있도록 별명과 즐겨찾기는 내부적으로 유지돼요. 한번 더 설정해주면 전체 적용돼요.*]]  \n"
            "2. **가까운 제공 일정**  \n"
            "10일 내 메뉴가 제공된다면, 찾아가실 수 있도록 일시, 장소, 가격을 제공해드려요.  \n"
        )

    with st.expander("**식당 검색 방법**"):
        st.markdown(
                "1. 왼쪽의 검색 대상을 식당으로 설정해주세요.  \n"
                "2. 검색창에 원하는 식당이나 장소 일부를 입력하고 엔터를 눌러주세요.  \n"
                ":small[:gray[*Tip: 검색어가 없으면 모든 식당이 나와요.*]]  \n"
                "3. 아래에서 원하는 식당을 골라주세요.  \n"
        )

    with st.expander("**식당에 나오는 정보**"):
        st.markdown(
                "1. 식당의 위치와 전화번호를 알려드려요.  \n"
                "2. 지도를 이용해 상세한 위치를 알려드려요.  \n"
                ":small[:gray[*Tip: 지도에서 열기 버튼을 누르면 구글 길찾기 등 여러 기능을 이용할 수 있어요.*]]"
        )


if __name__ == "__main__":
    main()
