"""Regression checks for single-turn reasoning, separate from the model's scored cases."""
import ast

import pytest

from app.services.closed_reasoning import _same_class, compound_arithmetic, problem, standalone_exercise
from test.qwen_reasoning import fixtures


def test_reasoning_groups_are_separate_and_fixed():
    _, digest = fixtures()
    assert digest == "2af607633ff43519dd0af3368362fe9cd60715f92efbbdc68ed2caea8e5a9a10"
    assert fixtures("unseen")[1] == "da776f4adfa81eee9a1788b26e5307b2556dfdfa26d04dc980df9939c28430d4"
    assert fixtures("control")[1] == "ecf4c00cea42c3c4bef5846e80355bafcc2c75a5dffc023c1c0fdd855ff0a351"


@pytest.mark.parametrize("a,b,match", [
    ("delfín","delfines",True), ("camión","camiones",True), ("pez","peces",True),
    ("árbol","árboles",True), ("ave","aves",True), ("año","anos",False),
    ("papá","papa",False), ("pingüino","pinguinos",False), ("barco","barcos",True),
])
def test_qwen_class_names(a, b, match):
    assert _same_class(a, b) is _same_class(b, a) is match


@pytest.mark.parametrize("expression", [
    "6+8", "x+4*2", "1+2+3+4+5+6", "(9%2)+3", "2**3+1", "fn(2)+3+4", "10+True*2",
    "2*(1.5+3)", "4+1/2", "10000*3-2", "3*[1+2]", "1+(-2)*4",
])
def test_compound_rejects_unsupported_nodes(expression):
    assert compound_arithmetic(ast.parse(expression, mode="eval").body) is None


@pytest.mark.parametrize("query", [
    "Calcula 11 - 2 * 4. Explica cómo llegaste al resultado.",
    "Calcula 1 + 2 * x. Responde solo con el número.",
    "Calcula 1 + 2 * 3. Responde solo con el número. Añade mis notas.",
    "Tenía 4 discos. Recibí 3 y luego vendí 2. ¿Cuántas cajas tengo ahora? Responde solo con el número.",
    "Compro 2 bolígrafos a 4 pesos cada uno y pago con 15 dólares. ¿Cuánto me sobra? Responde solo con el número.",
    "Un curso empieza a las 23:50 y termina a las 00:12. ¿Cuántos minutos dura? Responde solo con el número.",
    "Una cita inicia a las 10:65 y acaba a las 13:00. ¿Cuántos minutos dura? Responde solo con el número.",
    "Se reparten 35 cajas por igual entre 0 familias. ¿Cuántas cajas recibe cada familia? Responde solo con el número.",
    "Se reparten 17 cajas por igual entre 4 familias. ¿Cuántas cajas recibe cada familia? Responde solo con el número.",
    "Ana llegó antes que Luz. Sol llegó antes que Luz. ¿Quién llegó primero? Responde solo con el nombre.",
    "Ali llegó antes que Nicolás. Nicolás llegó antes que Ali. ¿Quién llegó primero? Responde solo con el nombre.",
    "Ada es más alta que Kira. Rosa es mayor que Ada. ¿Quién es la mayor? Responde solo con el nombre.",
    "Todos los loros son animales. Todos los libros son objetos. ¿Todos los loros son objetos? Responde solo con sí o no.",
    "Todos los vasos son recipientes. Todos los recipientes son objetos. ¿Algún vaso es un objeto? Responde solo con sí o no.",
    "Una mesa cuesta 95 euros y tiene un descuento del 25 %. ¿Cuánto pago? Responde solo con el número.",
    "Un vaso cuesta 20 euros y tiene un descuento del 200 %. ¿Cuánto pago? Responde solo con el número.",
    "Tenía 60 piezas. Perdí 4 y luego compré 1. ¿Cuántas piezas tengo ahora? Responde solo con el número." + "x"*400,
])
def test_rejects_ambiguous_incomplete_or_context_dependent_requests(query):
    assert not standalone_exercise(query)


@pytest.mark.asyncio
async def test_precedence_and_order_use_only_confirmed_steps():
    plan = problem("Calcula 46 - (5 + 7) × 3. Devuelve solo el número.")
    requests = []
    replies = iter(["9", "12", "36", "10"])

    async def ask(_, text):
        requests.append(text)
        return next(replies)

    assert await plan.solve(ask) == "10"
    assert requests == ["5+7", "Calcula 5 + 7.", "12*3", "46-36"]
    assert all("10" not in prompt for prompt in requests)


@pytest.mark.asyncio
async def test_order_requires_a_consistent_position():
    plan = problem("José llegó antes que Noa. Noa llegó antes que Elio. ¿Quién llegó segundo? Responde solo con el nombre.")
    replies = iter(["Elio", "Noa"])

    async def ask(_, text):
        assert "José" in text and "Noa" in text and "Elio" in text
        return next(replies)

    assert await plan.solve(ask) == "Noa"


@pytest.mark.asyncio
async def test_deduction_never_sends_or_substitutes_the_verdict():
    from app.services.closed_reasoning import UnverifiedStep
    query = "Todos los delfines son mamíferos. Ningún mamífero es un árbol. ¿Algún delfín es un árbol? Responde solo con sí o no."
    plan = problem(query)
    messages = []

    async def ask(_, text):
        messages.append(text)
        return "Sí"

    with pytest.raises(UnverifiedStep):
        await plan.solve(ask)
    assert messages == ["x pertenece a B. Ningún B pertenece a C. ¿x pertenece a C?", query]
