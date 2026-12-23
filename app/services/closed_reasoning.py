"""Small, self-contained exercises. Parse operands and relations, never run supplied code."""
from __future__ import annotations

import ast
from dataclasses import dataclass
from fractions import Fraction
import operator
import re


class UnverifiedStep(ValueError):
    """Do not forward a failed model step to another request."""


_OPERATORS = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*"}
_CHECKS = {"+": operator.add, "-": operator.sub, "*": operator.mul}
_CALCULATOR = "You are a calculator. Output the number only."


@dataclass(frozen=True)
class Calculation:
    left: str | Calculation
    op: str
    right: str | Calculation

    async def solve(self, ask) -> str:
        # Each non-literal operand is the verified output of an earlier model call.
        a = await self.left.solve(ask) if isinstance(self.left, Calculation) else self.left
        b = await self.right.solve(ask) if isinstance(self.right, Calculation) else self.right
        for instruction, expression in (
            (_CALCULATOR, f"{a}{self.op}{b}"),
            ("Responde solo con el resultado entero.", f"Calcula {a} {self.op} {b}."),
        ):
            answer = await ask(instruction, expression)
            if not re.fullmatch(r"0|-?[1-9][0-9]{0,8}", answer):
                continue
            if self.op == "/":
                correct = int(b) > 0 and int(answer) * int(b) == int(a)
            else:
                correct = int(answer) == _CHECKS[self.op](int(a), int(b))
            if correct:
                return answer
        raise UnverifiedStep


def _tree(node):
    if isinstance(node, ast.Constant) and type(node.value) is int and 0 <= node.value <= 9999:
        return str(node.value)
    if not isinstance(node, ast.BinOp) or type(node.op) not in _OPERATORS:
        return None
    left, right = _tree(node.left), _tree(node.right)
    if left is not None and right is not None:
        return Calculation(left, _OPERATORS[type(node.op)], right)
    return None


def compound_arithmetic(node):
    """Only two to four binary steps. Leave single operations to the original adapter."""
    if isinstance(node, ast.BinOp) and 2 <= sum(isinstance(n, ast.BinOp) for n in ast.walk(node)) <= 4:
        return _tree(node)
    return None


_NUMBER = r"(?:0|[1-9][0-9]{0,3})"
_WORD = r"[a-záéíóúüñ]{2,24}"
_N = rf"({_NUMBER})"
_HM = r"([01]?[0-9]|2[0-3]):([0-5][0-9])"
_CHANGE = {"recibí": "+", "gané": "+", "compré": "+", "añadí": "+",
           "regalé": "-", "perdí": "-", "vendí": "-", "gasté": "-"}
_VERB = "(" + "|".join(_CHANGE) + ")"
_FORMAT = re.compile(r"(.*?)\s+(?:responde|contesta|devuelve) solo (?:con )?el (n[uú]mero|nombre)\.?", re.I)
_STOCK = re.compile(
    rf"ten[ií]a {_N} ({_WORD})\. {_VERB} {_N} y (?:luego |después |despues )?{_VERB} {_N}\. "
    r"¿cu[áa]nt[oa]s \2 (?:tengo|me quedan)(?: ahora)?\?"
)
_PURCHASE = re.compile(
    rf"(?:compro|compré) {_N} {_WORD} a {_N} ({_WORD}) cada un[oa] y (?:pago|pagué) con {_N} \3\. "
    r"¿cu[áa]nto (?:cambio recibo|me devuelven|me sobra|me queda|recibo de cambio)\?"
)
_DISCOUNT = re.compile(
    rf"(?:un|una|el|la) {_WORD} cuesta {_N} {_WORD} y (?:tiene|recibe) un descuento del {_N} ?%\. "
    r"¿(?:cu[áa]nto pago|cu[áa]l es el precio final|cu[áa]nto cuesta ahora|cu[áa]nto pagar[ée])\?"
)
_SHARE = re.compile(
    rf"se (?:reparten|distribuyen|dividen) {_N} ({_WORD}) (?:por igual|en partes iguales) entre {_N} ({_WORD})\. "
    rf"¿cu[áa]nt[oa]s \2 (?:recibe|hay en|tiene) cada ({_WORD})\?"
)
_INTERVAL = re.compile(
    rf"(?:un|una|el|la) {_WORD} (?:empieza|comienza|inicia) a las {_HM} y (?:termina|acaba|finaliza) a las {_HM}\. "
    r"¿cu[áa]ntos minutos dura\?"
)


def _calculation(body):
    expr = re.fullmatch(r"(?:calcula|cu[áa]nto es) ([0-9 ()+*×-]{3,65})[.?]?", body)
    if expr:
        try:
            return compound_arithmetic(ast.parse(expr[1].replace("×", "*"), mode="eval").body)
        except (SyntaxError, ValueError):
            return None
    if stock := _STOCK.fullmatch(body):
        start, _, first, x, second, y = stock.groups()
        return Calculation(Calculation(start, _CHANGE[first], x), _CHANGE[second], y)
    if sale := _PURCHASE.fullmatch(body):
        amount, price, _, paid = sale.groups()
        return Calculation(paid, "-", Calculation(amount, "*", price))
    if discount := _DISCOUNT.fullmatch(body):
        price, percent = discount.groups()
        rate = Fraction(int(percent), 100)
        if 0 < rate < 1 and int(price) % rate.denominator == 0:
            saving = Calculation(price, "/", str(rate.denominator))
            if rate.numerator != 1:
                saving = Calculation(saving, "*", str(rate.numerator))
            return Calculation(price, "-", saving)
    if share := _SHARE.fullmatch(body):
        amount, _, count, plural, singular = share.groups()
        if plural in (singular + "s", singular + "es") and int(count) and int(amount) % int(count) == 0:
            return Calculation(amount, "/", count)
    if span := _INTERVAL.fullmatch(body):
        h1, m1, h2, m2 = map(int, span.groups())
        if (h1, m1) <= (h2, m2):
            hours = Calculation(str(h2), "-", str(h1))
            minutes = Calculation(Calculation(hours, "*", "60"), "+", str(m2))
            return Calculation(minutes, "-", str(m1))
    return None


_ARRIVAL = re.compile(rf"({_WORD}) lleg[óo] (antes|despu[ée]s) que ({_WORD})", re.I)
_COMPARISON = re.compile(rf"({_WORD}) es (mayor|menor|m[áa]s (?:alt[oa]|baj[oa]|joven)) que ({_WORD})", re.I)
_POSITION = re.compile(r"¿qui[ée]n lleg[óo] (?:en )?(primer[oa]?|segund[oa]|tercer[oa]?|[úu]ltim[oa])(?: lugar)?\?", re.I)
_EXTREME = re.compile(r"¿qui[ée]n es (?:el |la )?(mayor|menor|m[áa]s (?:alt[oa]|baj[oa]|joven))\?", re.I)


def _axis(relation):
    relation = relation.casefold()
    if relation.startswith(("antes", "despu")):
        return "arrival", relation == "antes"
    if relation in ("mayor", "menor") or "joven" in relation:
        return "age", relation == "mayor"
    return "height", "alt" in relation


@dataclass(frozen=True)
class Ranking:
    edges: tuple[tuple[str, str], ...]
    position: int
    original: str

    async def solve(self, ask) -> str:
        # The middle participant occurs in both comparisons. An endpoint occurs
        # on just one side. Never pass a sorted order or an answer key to Qwen.
        left, right = zip(*self.edges)
        if self.position == 1:
            rule = "¿Qué nombre se repite dos veces? Escribe solo ese nombre."
            values = ", ".join(name for edge in self.edges for name in edge)
        else:
            first, second = (left, right) if self.position == 0 else (right, left)
            rule = "Devuelve solo el nombre que aparece en A pero no en B."
            values = f"A: {', '.join(first)}\nB: {', '.join(second)}"
        prompts = [(None, self.original), (rule, values)]
        if self.position == 1:
            prompts.reverse()
        for instruction, question in prompts:
            answer = await ask(instruction, question)
            name = answer.casefold().rstrip(".")
            before = any(name == x.casefold() for x in left)
            after = any(name == x.casefold() for x in right)
            if (before, after) == ((True, False), (True, True), (False, True))[self.position]:
                return answer
        raise UnverifiedStep


def _ranking(body, original):
    parts = body.split(". ")
    if len(parts) != 3:
        return None
    if target := _POSITION.fullmatch(parts[2]):
        axis = "arrival"
        position = {"p": 0, "s": 1}.get(target[1][0].casefold(), 2)
    elif target := _EXTREME.fullmatch(parts[2]):
        axis, higher = _axis(target[1])
        position = 0 if higher else 2
    else:
        return None
    edges = []
    for fact in parts[:2]:
        relation = (_ARRIVAL if axis == "arrival" else _COMPARISON).fullmatch(fact)
        if not relation:
            return None
        x, label, y = relation.groups()
        category, forward = _axis(label)
        if axis != category or x.casefold() == y.casefold():
            return None
        edges.append((x, y) if forward else (y, x))
    # Only accept complete, acyclic orders with three distinct people.
    first, second = (set(name.casefold() for name in column) for column in zip(*edges))
    if len(first) == len(second) == 2 and len(first | second) == 3:
        return Ranking(tuple(edges), position, original)
    return None


_FACT = re.compile(
    rf"(todos los|todas las|ning[uú]n|ninguna|alg[uú]n|alguna|el|la) ({_WORD}) "
    rf"(?:son|es) (?:un |una )?({_WORD})"
)
_YES_NO = re.compile(r"(.+)\. (.+)\. ¿(.+)\? (?:responde|contesta|devuelve) solo con s[íi] o no\.?")


def _same_class(x, y):
    if x == y:
        return True
    singular, plural = sorted((x, y), key=len)
    if singular.endswith("z"):
        return plural == singular[:-1] + "ces"
    if singular[-1] in "aeiouáéíóú":
        return plural == singular + "s"
    # A final stressed syllable may lose its acute accent (delfín / delfines).
    # Keep ñ and ü distinct and do not fold different singular words together.
    accents = str.maketrans("áéíóú", "aeiou")
    return plural.translate(accents) == singular.translate(accents) + "es"


@dataclass(frozen=True)
class Deduction:
    text: str
    excluded: bool

    async def solve(self, ask) -> str:
        # Rename the linked classes consistently. The quantifier comes from the
        # second premise, independently of the vocabulary or the expected answer.
        quantifier = "Ningún" if self.excluded else "Todo"
        abstract = f"x pertenece a B. {quantifier} B pertenece a C. ¿x pertenece a C?"
        for instruction, query in (("Solo responde con sí o no. Usa lógica deductiva.", abstract), (None, self.text)):
            answer = await ask(instruction, query)
            word = answer.casefold().rstrip(".").replace("í", "i")
            if word in ("si", "no") and (word == "no") == self.excluded:
                return answer
        raise UnverifiedStep


def _deduction(text):
    """Only accept connected premises of the form A in B, B included in or disjoint from C."""
    clauses = _YES_NO.fullmatch(text.casefold())
    if not clauses:
        return None
    facts = [_FACT.fullmatch(part) for part in clauses.groups()]
    if not all(facts):
        return None
    first, second, question = [match.groups() for match in facts]
    for a, b in ((first, second), (second, first)):
        individual = a[0] in ("el", "la")
        if not (individual or a[0].startswith("tod")) or not b[0].startswith(("tod", "ning")):
            continue
        if not (_same_class(a[2], b[1]) and _same_class(a[1], question[1]) and _same_class(b[2], question[2])):
            continue
        excluded = b[0].startswith("ning")
        if individual and question[0] in ("el", "la"):
            return Deduction(text, excluded)
        # Universal inclusion does not establish existence. Only answer an existential
        # question when the two classes are explicitly disjoint.
        if not individual and question[0].startswith("alg" if excluded else "tod"):
            return Deduction(text, excluded)
    return None


def problem(text):
    """Match the entire request, including the requested response format."""
    if len(text) > 360:
        return None
    text = " ".join(text.split())
    match = _FORMAT.fullmatch(text)
    if not match:
        return _deduction(text)
    if match[2].casefold() == "nombre":
        return _ranking(match[1], text)
    return _calculation(match[1].casefold())


def standalone_exercise(text):
    return problem(text) is not None
