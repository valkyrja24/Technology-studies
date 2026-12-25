import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True

from ramka import pidkliuchytys, zapyt
from zapuskach import HOST, PORT_KERUVANNIA

TEKA = os.path.dirname(os.path.abspath(__file__))
SEREDOVYSHCHE = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1",
                     PYTHONDONTWRITEBYTECODE="1")
PORT_BROKERA = 50030
PROHONIV = 3
SHMATKY = (10, 2, 1)
MEREZHA_MS = 5
VYDYMIST = 5
OBITSIANKA = 10
ZBIH = "результат збігається з послідовним"


def chyslo(x, znak=False):
    return (f"{x:+.2f}" if znak else f"{x:.2f}").replace(".", ",")


def vykonaty(*args):
    r = subprocess.run([sys.executable, *args], cwd=TEKA, env=SEREDOVYSHCHE,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       text=True, encoding="utf-8", errors="replace")
    return r.stdout


def port_vilnyi(port):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex((HOST, port)) != 0


def chekaty(umova, sekund, shcho):
    kinets = time.monotonic() + sekund
    while not umova():
        if time.monotonic() > kinets:
            raise RuntimeError(f"не дочекались: {shcho}")
        time.sleep(0.1)


def stan_brokera():
    s = pidkliuchytys(PORT_BROKERA, 5)
    try:
        return zapyt(s, {"dia": "stan"})
    finally:
        s.close()


class Stend:
    def __init__(self, konfig="stend.json"):
        self.konfig = konfig

    def __enter__(self):
        self.shliakh = os.path.join(tempfile.mkdtemp(), "up.log")
        self.fail = open(self.shliakh, "w", encoding="utf-8")
        self.p = subprocess.Popen([sys.executable, "zapuskach.py", "up", "--konfig", self.konfig],
                                  cwd=TEKA, env=SEREDOVYSHCHE, stdout=self.fail,
                                  stderr=subprocess.STDOUT)
        try:
            chekaty(lambda: self.tekst().count("під'єднався до брокера") >= 3, 30, "три працівники")
        except RuntimeError:
            print(self.tekst())
            self.__exit__()
            raise
        return self

    def __exit__(self, *_):
        vykonaty("zapuskach.py", "down")
        try:
            self.p.wait(10)
        except subprocess.TimeoutExpired:
            self.p.kill()
        self.fail.close()
        shutil.rmtree(os.path.dirname(self.shliakh), ignore_errors=True)
        chekaty(lambda: port_vilnyi(PORT_BROKERA) and port_vilnyi(PORT_KERUVANNIA), 15, "вільні порти")

    def tekst(self):
        with open(self.shliakh, encoding="utf-8", errors="replace") as f:
            return f.read()

    def podii(self):
        vidbir = []
        for r in self.tekst().splitlines():
            if r.startswith("[запускач") and "запущено (pid" not in r and "стенд піднято" not in r:
                vidbir.append(r)
            elif "повертаю в чергу" in r:
                vidbir.append(r.strip())
        return vidbir


def rozibraty(vyvid):
    chas = re.search(r"час через брокер: ([\d.]+) с", vyvid)
    if not chas:
        raise RuntimeError("координатор не завершив роботу:\n" + vyvid)
    brak = re.search(r"бракує рядків: (\d+)", vyvid)
    return {
        "chas": float(chas.group(1)),
        "rozsylka": float(re.search(r"розсилка завдань ([\d.]+) с", vyvid).group(1)),
        "hto": re.search(r"обслужили: (.*)", vyvid).group(1),
        "dublikativ": int(re.search(r"дублікатів: (\d+)", vyvid).group(1)),
        "brakuie": int(brak.group(1)) if brak else 0,
        "zbih": ZBIH in vyvid,
    }


def koordynator(shmatok=10, bez_postupu=False):
    args = ["koordynator.py", "--shmatok", str(shmatok)]
    return rozibraty(vykonaty(*args, *(["--bez-postupu"] if bez_postupu else [])))


def zlamaty(komanda, pislia_koordynatora=None, dochekatys=None, konfig="stend.json"):
    with Stend(konfig) as s:
        p = subprocess.Popen([sys.executable, "koordynator.py", "--shmatok", "10"], cwd=TEKA,
                             env=SEREDOVYSHCHE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, encoding="utf-8", errors="replace")
        time.sleep(2)
        if p.poll() is not None:
            raise RuntimeError("координатор закінчив раніше, ніж вузол зламано")
        t0 = time.monotonic()
        vykonaty("zapuskach.py", *komanda)
        perevydano = None
        while perevydano is None and p.poll() is None:
            if "повертаю в чергу" in s.tekst():
                perevydano = time.monotonic() - t0
            time.sleep(0.02)
        r = rozibraty(p.communicate()[0])
        r["perevydano"] = perevydano
        if pislia_koordynatora:
            r["broker"] = pislia_koordynatora()
            r["stan_pid_chas"] = vykonaty("zapuskach.py", "stan").rstrip()
        chekaty(lambda: dochekatys in s.tekst(), 30, dochekatys)
        time.sleep(3)
        r["stan"] = vykonaty("zapuskach.py", "stan").rstrip()
        if not pislia_koordynatora:
            r["broker"] = stan_brokera()
        r["povtor"] = koordynator()
        r["podii"] = [x for x in s.podii() if "down" not in x]
    print(f"  {' '.join(komanda)}: {chyslo(r['chas'])} с, бракує {r['brakuie']}, "
          f"повторний запуск: {'збіг' if r['povtor']['zbih'] else 'НЕ збіг'}")
    return r


def systema():
    if os.name == "nt" and sys.getwindowsversion().build >= 22000:
        return "Windows 11"
    return f"{platform.system()} {platform.release()}"


def protsesor():
    if os.name != "nt":
        try:
            with open("/proc/cpuinfo", encoding="utf-8") as f:
                nazva = re.search(r"model name\s*:\s*(.*)", f.read()).group(1)
        except (OSError, AttributeError):
            nazva = platform.machine()
        return nazva, None
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                        r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
        nazva = winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
    try:
        v = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "(Get-CimInstance Win32_Processor).NumberOfCores"],
                           capture_output=True, text=True, timeout=30).stdout
        return nazva, int(v.split()[0])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return nazva, None


def zamiriaty():
    d = {}
    print("крок 0: рамка й еталон")
    ramka = vykonaty("perevirka_ramky.py")
    if "пройдено 5 з 5" not in ramka:
        raise RuntimeError(ramka)
    vykonaty("koordynator.py", "--poslidovno")
    with open(os.path.join(TEKA, "etalon.json"), encoding="utf-8") as f:
        d["etalon"] = json.load(f)
    print(f"  послідовно {chyslo(d['etalon']['chas'])} с, сума {d['etalon']['suma']}")

    print("крок 1: три вузли")
    with Stend() as s:
        d["start"] = [x for x in s.tekst().splitlines() if x.startswith("[запускач")]
        d["stan"] = vykonaty("zapuskach.py", "stan").rstrip()
        d["zvychaino"] = [koordynator() for _ in range(PROHONIV)]
    print("  " + " / ".join(chyslo(r["chas"]) for r in d["zvychaino"]) + " с")

    print("кроки 2-4: поломки")
    d["stop"] = zlamaty(["stop", "P2"], dochekatys="P2 перезапущено")
    d["pauza5"] = zlamaty(["pauza", "P2", "5"], dochekatys="P2 розморожено")
    d["pauza15"] = zlamaty(["pauza", "P2", "15"], stan_brokera, "P2 розморожено")
    d["broker"] = zlamaty(["stop", "broker"], dochekatys="broker перезапущено")

    print("проєкт: ті самі поломки з тайм-аутом видимості")
    d["p_stop"] = zlamaty(["stop", "P2"], dochekatys="P2 перезапущено", konfig="stend-proekt.json")
    d["p_pauza"] = zlamaty(["pauza", "P2", "15"], dochekatys="P2 розморожено", konfig="stend-proekt.json")

    print("крок 5: ціна мережі")
    d["merezha"] = {}
    for ms, konfig in ((0, "stend.json"), (MEREZHA_MS, "stend-merezha.json")):
        with Stend(konfig):
            for k in SHMATKY:
                prohony = [koordynator(k, True) for _ in range(PROHONIV)]
                d["merezha"][ms, k] = prohony
                print(f"  +{ms} мс, шматок {k}: " + " / ".join(chyslo(r["chas"]) for r in prohony) + " с")
    return d


def perevirka(d):
    zauvazhennia = []
    if not all(r["zbih"] for r in d["zvychaino"]):
        zauvazhennia.append("крок 1: результат не збігся з послідовним")
    for k in ("stop", "pauza5"):
        if not d[k]["zbih"]:
            zauvazhennia.append(f"{k}: очікувався повний результат, а бракує {d[k]['brakuie']}")
    for k in ("pauza15", "broker"):
        if not d[k]["brakuie"]:
            zauvazhennia.append(f"{k}: очікувалась втрата рядків, а результат повний")
    if not any("повертаю в чергу" in x for x in d["stop"]["podii"]):
        zauvazhennia.append("stop: брокер нічого не повернув у чергу")
    if d["pauza15"]["broker"]["v_roboti"] != 1:
        zauvazhennia.append("pauza15: у брокера «в роботі» не одне завдання")
    for k in ("p_stop", "p_pauza"):
        if not d[k]["zbih"]:
            zauvazhennia.append(f"{k}: очікувався повний результат, а бракує {d[k]['brakuie']}")
        if d[k]["perevydano"] is None or d[k]["perevydano"] > OBITSIANKA:
            zauvazhennia.append(f"{k}: завдання не перевидано за {OBITSIANKA} с")
    if not all(r["zbih"] for p in d["merezha"].values() for r in p):
        zauvazhennia.append("крок 5: є прогін, що не збігся з послідовним")
    if not all(d[k]["povtor"]["zbih"] for k in ("stop", "pauza5", "pauza15", "broker", "p_stop", "p_pauza")):
        zauvazhennia.append("після якоїсь поломки повторний запуск не дав повного результату")
    return zauvazhennia


def blok(*chastyny):
    return "```\n" + "\n".join(chastyny) + "\n```"


def pidsumok(r):
    return "збігається" if r["zbih"] else f"бракує рядків: {r['brakuie']}"


def zvit(d):
    nazva, fiz = protsesor()
    et = d["etalon"]
    posl = et["chas"]
    baza = min(d["zvychaino"], key=lambda r: r["chas"])
    nai = {k: min(r["chas"] for r in v) for k, v in d["merezha"].items()}
    yadra = f"{fiz} / {os.cpu_count()}" if fiz else f"? / {os.cpu_count()}"
    v_cherzi = sum(d["pauza15"]["broker"]["cherhy"].values())
    cherhy_pislia = sum(d["broker"]["broker"]["cherhy"].values())

    polomky = "\n".join(
        f"| {n} | {chyslo(r['chas'])} с | {chyslo(r['chas'] - baza['chas'], True)} с | {r['hto']} "
        f"| {r['dublikativ']} | {pidsumok(r)} |"
        for n, r in (("без поломок", baza), ("`stop P2`", d["stop"]), ("`pauza P2 5`", d["pauza5"]),
                     ("`pauza P2 15`", d["pauza15"]), ("`stop broker`", d["broker"])))
    merezha = "\n".join(
        f"| {k} | {-(-et['H'] // k)} | {chyslo(nai[0, k])} с | {chyslo(nai[MEREZHA_MS, k])} с "
        f"| {chyslo(nai[MEREZHA_MS, k] - nai[0, k], True)} с | ×{chyslo(posl / nai[0, k])} "
        f"| ×{chyslo(posl / nai[MEREZHA_MS, k])} |" for k in SHMATKY)
    rozrakhunok = "\n".join(
        f"| {k} | {-(-et['H'] // k) * 3} | {chyslo(-(-et['H'] // k) * 3 * MEREZHA_MS / 1000)} с "
        f"| {chyslo(nai[MEREZHA_MS, k])} с |" for k in SHMATKY)
    povilnishi = [k for k in SHMATKY if nai[MEREZHA_MS, k] >= posl]
    if povilnishi:
        mezha = (f"За +{MEREZHA_MS} мс розподілена версія стає повільнішою за одну машину "
                 f"({chyslo(posl)} с) на шматку {max(povilnishi)}: "
                 f"{chyslo(nai[MEREZHA_MS, max(povilnishi)])} с.")
    else:
        mezha = (f"За +{MEREZHA_MS} мс навіть шматок 1 ({chyslo(nai[MEREZHA_MS, 1])} с) лишився "
                 f"швидшим за одну машину ({chyslo(posl)} с), але від виграшу залишилось "
                 f"×{chyslo(posl / nai[MEREZHA_MS, 1])} замість ×{chyslo(posl / nai[0, 1])}.")
    prohony = " / ".join(chyslo(r["chas"]) for r in d["zvychaino"])
    proekt = "\n".join(
        f"| {n} | {'—' if r['perevydano'] is None else chyslo(r['perevydano']) + ' с'} "
        f"| {chyslo(r['chas'])} с | {r['hto']} | {r['dublikativ']} | {pidsumok(r)} |"
        for n, r in (("`stop P2`", d["p_stop"]), ("`pauza P2 15`", d["p_pauza"])))

    return f"""# Практична 14 — звіт

Булатникова Дар'я, 416-пр

## Умови заміру

| Параметр | Значення |
|---|---|
| Процесор | {nazva} |
| Ядер фізичних / логічних | {yadra} |
| ОС, Python | {systema()}, Python {platform.python_version()} |
| Розмір задачі | {et['W']}×{et['H']}, max_iter={et['MAX_ITER']} |
| Вузли | брокер із підтвердженням і 3 працівники, усі на одному комп'ютері |
| Кількість прогонів | кроки 1 і 5 — {PROHONIV}, у таблицях мінімум; кожна поломка — 1 |
| Що входить у замір | розсилка завдань, обчислення, збирання результатів; запуск вузлів не входить |

Поломку вмикала через 2 с після старту координатора. Перед кожною поломкою стенд піднімала заново, тому лічильники перезапусків починаються з нуля. Усі заміри повторює `python zamir.py`.

## Крок 0. Еталон

`perevirka_ramky.py` — пройдено 5 з 5. Послідовно: **{chyslo(posl)} с**, контрольна сума `{et['suma']}`.

## Крок 1. Три вузли

{blok('$ python zapuskach.py up', *d['start'], '', '$ python zapuskach.py stan', d['stan'])}

`python koordynator.py --shmatok 10`: {prohony} с, мінімум **{chyslo(baza['chas'])} с** (×{chyslo(posl / baza['chas'])}). Обслужили: {baza['hto']}. Результат {pidsumok(baza)} з послідовним.

## Кроки 2–4. Поломки

| Що зроблено | Час | Різниця | Обслужили | Дублікатів | Результат |
|---|---|---|---|---|---|
{polomky}

## Крок 2. Убити працівника

{blok('$ python zapuskach.py stop P2', *d['stop']['podii'], '', '$ python zapuskach.py stan', d['stop']['stan'])}

Жоден рядок не загубився, бо в `stend.json` брокер запущено з `--pidtverdzhennya`. Видане завдання брокер не викидає, а тримає в списку «в роботі», доки працівник не надішле `pidtverdyty`. Коли процес P2 убито, операційна система закрила його з'єднання, брокер це побачив і повернув непідтверджене завдання на початок черги. Його зробив інший вузол.

Це доставка «щонайменше раз»: якби P2 помер уже після надсилання результату, але до підтвердження, завдання зробили б двічі, і координатор відкинув би дублікат.

Перезапуск потрібен для іншого. Дані рятує підтвердження, а запускач повертає третього працівника, щоб решта роботи не лягла на двох.

## Крок 3. Заморозити працівника

Пауза 5 с:

{blok('$ python zapuskach.py pauza P2 5', *d['pauza5']['podii'])}

Завдання, яке P2 тримав у момент заморозки, чекало разом із ним. Після розморожування P2 дорахував його з того самого місця, тому результат повний.

Пауза 15 с:

{blok('$ python zapuskach.py pauza P2 15', *d['pauza15']['podii'], '', '$ python zapuskach.py stan      # одразу після того, як координатор здався', d['pauza15']['stan_pid_chas'])}

Координатор 10 с не отримував жодного результату (`--taimaut 10`) і припинив чекати: бракує рядків — **{d['pauza15']['brakuie']}**, тобто одне завдання. У цей момент у черзі брокера лежало завдань: {v_cherzi}, «в роботі»: {d['pauza15']['broker']['v_roboti']}. Завдання не зникло, воно числилося за P2.

**Чому завдання вбитого P2 повернулось, а замороженого — ні.** Брокер повертає завдання лише тоді, коли обривається з'єднання. Убитий процес з'єднання втрачає. Заморожений процес існує, його сокет відкритий, TCP не бачить нічого підозрілого. Для брокера це просто працівник, який довго рахує.

**Чи помітив запускач.** Ні. Він перевіряє тільки, чи процес завершився (`poll()`), а P2 не завершився, тому перезапусків 0. Під час паузи `stan` пише «заморожено» лише тому, що заморозив його сам запускач. Справжнє зависання він показував би як «працює».

Отже, `stop` — це відмова, яку видно, а `pauza` — відмова, яку не відрізнити від повільної роботи. Помітити її можна тільки за часом: тайм-аутом на підтвердження в брокері або регулярним сигналом «я живий» від вузла.

## Крок 4. Убити брокер

{blok('$ python zapuskach.py stop broker', *d['broker']['podii'], '', '$ python zapuskach.py stan', d['broker']['stan'])}

Координатор утратив з'єднання через {chyslo(d['broker']['chas'])} с від старту, бракує рядків: **{d['broker']['brakuie']}** з {et['H']}. Працівники теж утратили з'єднання, завершились і були перезапущені. Повторний запуск координатора на тому самому стенді: {chyslo(d['broker']['povtor']['chas'])} с, результат {pidsumok(d['broker']['povtor'])}.

**Чи повернув перезапуск дані.** Ні, тільки процеси. Черги й список «в роботі» брокер тримає в пам'яті, на диск нічого не пише. Після перезапуску в його чергах лежало завдань: {cherhy_pislia}. Усе, що не встигло дійти до координатора, втрачено, і роботу довелося починати спочатку. Підтвердження тут не допомагає, бо список непідтверджених зник разом із брокером.

**Єдина точка відмови** — брокер. Працівників три, і смерть одного система переживає, а брокер один, і через нього йде все. Координатор теж один, але його смерть коштує лише поточного запуску, стенд після неї працює. Щоб брокер переживав перезапуск, він мав би писати черги в журнал на диску, як учасники 2PC у практичній 13. Щоб переживав втрату машини — мати репліку.

## Крок 5. Скільки коштує мережа

Затримка — `--merezha-ms {MEREZHA_MS}` у брокера (`stend-merezha.json`), координатор із `--bez-postupu`. Послідовно: {chyslo(posl)} с.

| Шматок | Завдань | +0 мс | +{MEREZHA_MS} мс | Ціна мережі | Прискорення, +0 мс | Прискорення, +{MEREZHA_MS} мс |
|---|---|---|---|---|---|---|
{merezha}

{mezha}

Ціну мережі визначає кількість повідомлень, а не обсяг обчислень. На кожне завдання координатор робить три запити й на кожному чекає відповіді: покласти завдання, забрати результат, підтвердити його. Запити йдуть один за одним, тому це нижня межа часу, яку не зменшити додаванням працівників:

| Шматок | Запитів координатора | Лише очікування мережі | Заміряно |
|---|---|---|---|
{rozrakhunok}

На великому шматку очікування мале порівняно з обчисленнями. На шматку 1 більшу частину часу координатор чекає мережу. Це послідовна частина із закону Амдала, і вона росте разом із кількістю завдань.

## Проєкт. Завдання, яке не застрягає

Тема: наскрізна задача, Мандельброт через брокер. Обіцянка: якщо один працівник виходить з ладу, його завдання перевидається іншим за ≤ {OBITSIANKA} с, і картинка дораховується повністю.

З `stend.json` це правда лише для `stop`. Завдання завислого P2 брокер не повертає, поки той не прокинеться (крок 3). Тому в `broker.py` додано тайм-аут видимості: повідомлення, яке пролежало «в роботі» без підтвердження довше за `--vydymist` секунд, повертається в чергу, навіть якщо з'єднання живе. Так працює Amazon SQS. Увімкнено в `stend-proekt.json`, тайм-аут {VYDYMIST} с.

{blok('$ python zapuskach.py up --konfig stend-proekt.json', '$ python zapuskach.py pauza P2 15', *d['p_pauza']['podii'])}

| Поломка | Завдання знову в черзі через | Час запуску | Обслужили | Дублікатів | Результат |
|---|---|---|---|---|---|
{proekt}

Час у другій колонці рахується від моменту введення команди поломки, тому в ньому є й запуск самої команди. Тайм-аут брокер відлічує раніше, від видачі завдання, тому після паузи може вийти й трохи менше ніж {VYDYMIST} с. Обіцянка виконується в обох випадках. Та сама `pauza P2 15`, після якої в кроці 3 бракувало рядків ({d['pauza15']['brakuie']}), тепер дає повну картинку.

**Чому {VYDYMIST} с.** Тайм-аут має бути більшим за час одного завдання, інакше брокер забиратиме роботу в справних працівників, і меншим за {OBITSIANKA} с, які готовий чекати координатор. Одне завдання з 10 рядків рахується частки секунди, тож запас є з обох боків.

**Ціна — можливі дублікати.** Брокер не знає, чи P2 завис, чи просто повільний. Коли P2 прокинеться, він дорахує своє завдання й теж надішле результат. Для Мандельброта це нешкідливо: рядок залежить лише від свого номера, тому обидва результати однакові, і координатор відкидає другий. Якби завданням було «зняти 100 грн», таке перевидання зняло б гроші двічі.

## Компроміс CAP

Обрано **узгодженість (C)** замість доступності (A). Усі завдання й результати живуть в одному місці, у брокері, тому всі вузли бачать один стан, і двох різних версій черги не буває. Коли зв'язок із брокером зникає, працівники й координатор не продовжують роботу самі: координатор чесно пише, скільки рядків бракує (крок 4), а не видає неповну картинку за готову.

Для цієї задачі так і треба. Неповна картинка нікому не потрібна, а перерахувати її коштує кілька секунд. Доступність мала б сенс там, де краще застаріла відповідь, ніж жодної, наприклад у кеші.

## Висновок

Стенд піднімається однією командою й переживає смерть працівника без втрат, а з тайм-аутом видимості — і його зависання. Не переживає він смерті брокера: процес повертається за секунди, але черги втрачено, і запуск треба повторити.

## Що здивувало найбільше

Найбільше здивувало, що заморозити вузол гірше, ніж убити. Убитий P2 не коштував жодного рядка, а той самий P2 на паузі 15 с залишив картинку без {d['pauza15']['brakuie']} рядків, хоча два інші працівники останні 10 с простоювали й могли б їх порахувати. Завдання нікуди не зникло, просто ніхто не знав, що його час забирати. Через це я й додала в проєкт тайм-аут видимості.
"""


def main():
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    if not (port_vilnyi(PORT_BROKERA) and port_vilnyi(PORT_KERUVANNIA)):
        sys.exit("стенд уже піднято: спершу python zapuskach.py down")
    zhurnaly = os.path.join(TEKA, "zhurnaly")
    buly_zhurnaly = os.path.exists(zhurnaly)
    d = zamiriaty()
    if not buly_zhurnaly:
        shutil.rmtree(zhurnaly, ignore_errors=True)
    zauvazhennia = perevirka(d)
    nazva = "zvit-perevirte.md" if zauvazhennia else "zvit.md"
    with open(os.path.join(TEKA, nazva), "w", encoding="utf-8") as f:
        f.write(zvit(d))
    for z in zauvazhennia:
        print("УВАГА:", z)
    if zauvazhennia:
        print("текст звіту може не відповідати числам, запустіть ще раз")
    print(f"\nзаписано {nazva}")
    baza = min(r["chas"] for r in d["zvychaino"])
    odyn = min(r["chas"] for r in d["merezha"][MEREZHA_MS, 1])
    print(f"рядок для чату: Булатникова · 3 вузли {chyslo(baza)} с, збіг · stop P2 → "
          f"{'збіг' if d['stop']['zbih'] else 'не збіг'}, {chyslo(d['stop']['chas'])} с, перезапуск 1 с · "
          f"pauza 15 → бракує {d['pauza15']['brakuie']} · брокер → бракує {d['broker']['brakuie']} · "
          f"+5 мс шматок 1: {chyslo(odyn)} с")


if __name__ == "__main__":
    main()
