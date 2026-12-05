# Нативные редактируемые фигуры PowerPoint с жёлтыми ручками (`ppt-master` Canon)

> Provenance: `origin: hugohe3/ppt-master` (`#326`, ⭐46,526, MIT).
> Скрипт генерации: [`scripts/ppt_native_shapes.py`](../scripts/ppt_native_shapes.py).
> Триггеры: «нативные фигуры PowerPoint», «редактируемый pptx с ручками», «ppt-master».

## 1. Главный принцип: Native Geometry > Растровые/плоские плашки

Главная ошибка ИИ-генераторов PPTX — вставлять на слайд растровые PNG-картинки или сотни одинаковых плоских `MSO_SHAPE.RECTANGLE`, которые пользователь не может нормально отредактировать в PowerPoint.

Канон `ppt-master` использует **187 пресетов DrawingML (`<a:prstGeom prst="...">`)** с явными параметрами модификаторов **`<a:avLst><a:gd name="adj" fmla="val ..."/></a:avLst>`** (в 1/100 000 долях размера фигуры). В PowerPoint такие фигуры отображают **рабочие жёлтые ручки трансформации (yellow adjustment handles)**, привязанные коннекторы (`<p:cxnSp>`) и редактируемые нативные графики (`CategoryChartData`).

---

## 2. Таблица ключевых DrawingML пресетов и их жёлтых ручек (`a:gd`)

В OpenXML значения `adj` задаются в диапазоне `0..100000` (или `0..50000` для радиуса угла относительно меньшей стороны):

| Роль на слайде | `MSO_SHAPE` / `prst` | Имя ручки (`a:gd`) | Рекомендуемое значение (`fmla`) | Что регулирует жёлтая ручка в PowerPoint |
|---|---|---|---|---|
| Карточка с мягким углом | `ROUNDED_RECTANGLE` (`roundRect`) | `adj` | `val 8000` (мягкий 8%) · `val 16667` (дефолт) · `val 50000` (пилюля) | Радиус скругления углов без искажения при ресайзе |
| Срезанная техно-карточка | `SNIP_2_DIAG_RECTANGLE` (`snip2DiagRect`) | `adj1`, `adj2` | `adj1="val 10000"`, `adj2="val 0"` | Глубина диагонального среза верхнего/нижнего угла |
| Шаг процесса (стрелка-блок) | `PENTAGON` (`homePlate`) | `adj` | `val 22000` | Глубина стрелочного носика справа |
| Промежуточный шаг конвейера | `CHEVRON` (`chevron`) | `adj` | `val 22000` | Угол выреза слева и острия справа (идеально стыкуется в ряд) |
| Кольцевая доля / бублик | `DONUT` (`donut`) | `adj` | `val 18000` (тонкое кольцо) · `val 25000` | Толщина стенки кольца |
| Секторная дуга | `BLOCK_ARC` (`blockArc`) | `adj1`, `adj2`, `adj3` | `adj1="val 18000000"`, `adj2="val 0"`, `adj3="val 20000"` | Начальный/конечный угол (в 60 000-х градуса) и толщина дуги |
| Выноска с хвостиком | `ROUNDED_RECTANGULAR_CALLOUT` (`wedgeRoundRectCallout`) | `adj1`, `adj2`, `adj3` | `adj1="val -35000"`, `adj2="val 65000"`, `adj3="val 12000"` | Координаты (X, Y) острия выноски и скругление рамки |
| Фигурная скобка группировки | `LEFT_BRACE` / `RIGHT_BRACE` (`leftBrace` / `rightBrace`) | `adj1`, `adj2` | `adj1="val 8333"`, `adj2="val 50000"` | Кривизна плеч и положение центрального носика скобки |
| Трапеция воронки | `TRAPEZOID` (`trapezoid`) | `adj` | `val 18000` | Наклон боковых граней уровня воронки |
| Плашка с тегом (Header Card) | `ROUND_2_SAME_RECTANGLE` (`round2SameRect`) | `adj1`, `adj2` | `adj1="val 12000"`, `adj2="val 0"` | Скругление только двух верхних углов шапки карточки |

---

## 3. Как программно задавать `adj` через `python-pptx` и `oxml`

В `python-pptx` свойство `shape.adjustments[0] = 0.08` работает для базовых фигур (значения в `0.0 .. 1.0`), а для точного управления XML-формулами `<a:avLst>` используется прямой патч `prstGeom`:

```python
from pptx.oxml import parse_xml
from pptx.oxml.ns import nsdecls

def set_shape_adjustments(shape, adjustments: dict[str, int]) -> None:
    """Set exact OpenXML <a:gd name="adj*" fmla="val N"/> on any preset shape."""
    prst_geom = shape._element.xpath(".//a:prstGeom")[0]
    av_lst = prst_geom.find("{http://schemas.openxmlformats.org/drawingml/2006/main}avLst")
    if av_lst is not None:
        prst_geom.remove(av_lst)
    gd_xml = "".join(
        f'<a:gd name="{name}" fmla="val {int(val)}"/>'
        for name, val in adjustments.items()
    )
    prst_geom.append(parse_xml(f"<a:avLst {nsdecls('a')}>{gd_xml}</a:avLst>"))
```

---

## 4. Иерархия носителей на слайде (`Carrier Vocabulary` из `ppt-master`)

Перед генерацией каждого слайда выбери **Geometry Signature** (`Задача слайда → Композиционный ход → Нативный носитель`):

1. **Поток / Конвейер (3–6 шагов)** → Первая плашка `MSO_SHAPE.PENTAGON` (`homePlate`, `adj=22000`), последующие — `MSO_SHAPE.CHEVRON` (`chevron`, `adj=22000`) с отрицательным зазором или плотной стыковкой.
2. **Карточки KPI / Модули** → Подложка `MSO_SHAPE.ROUNDED_RECTANGLE` (`adj=8000`) + верхняя шапка `MSO_SHAPE.ROUND_2_SAME_RECTANGLE` (`adj1=8000, adj2=0`) + бейдж-пилюля (`adj=50000`).
3. **Количественное доказательство** → Нативный график `slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, ...)` (клиент может кликнуть правой кнопкой → «Изменить данные в Excel»).
4. **Сравнительная матрица** → Нативная таблица `slide.shapes.add_table(rows, cols, ...)` с явной заливкой заголовка и зеброй строк.
5. **Аннотация / Инсайт** → `MSO_SHAPE.WEDGE_R_RECT_CALLOUT` с направлением хвостика (`adj1`, `adj2`) точно на экстремум графика.

---

## 5. Быстрый запуск CLI (`scripts/ppt_native_shapes.py`)

```bash
# Сгенерировать эталонный .pptx со всеми нативными смарт-фигурами, жёлтыми ручками, нативным графиком и таблицей
python "~/.gemini/config/skills/pptx/scripts/ppt_native_shapes.py" \
  --demo \
  --out <state-dir>/tmp/native_smart_shapes_demo.pptx

# Собрать .pptx по JSON-спецификации слайдов
python "~/.gemini/config/skills/pptx/scripts/ppt_native_shapes.py" \
  --spec deck_spec.json \
  --out client_editable.pptx
```
