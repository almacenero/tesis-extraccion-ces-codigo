# Experimentos — ¿entrenamos modelos?

Respuesta corta: **el núcleo del trabajo no entrena nada, y eso es deliberado.** Hay un lugar
legítimo para un brazo supervisado, pero es opcional y hay que dimensionarlo bien.

## 1. Por qué el diseño actual no entrena

La hipótesis del trabajo dice, literalmente, que los modelos de lenguaje extraen información
estructurada **sin requerir corpus anotados extensos**. Los tres enfoques del núcleo son:

| | Enfoque | ¿Entrena? |
|---|---|---|
| **E1** | Reglas y expresiones regulares | No |
| **E2** | Modelo de lenguaje *zero-shot* | No |
| **E3** | Modelo de lenguaje con salida restringida por esquema | No |

Si el trabajo se apoyara en un modelo entrenado, **contradiría su propia hipótesis** y además
dispararía el alcance — que es exactamente lo único que la universidad dijo que va a calificar
en el anteproyecto («que el alcance esté adecuado a los objetivos y se alcance dentro del
tiempo»).

**El gold standard es para evaluar, no para entrenar.** Ese es su papel en el diseño.

## 2. Dónde sí cabe entrenar: el brazo E4

Sin un brazo supervisado, la comparación es «reglas contra LLM», que es una afirmación débil.
La pregunta PI1 original —cómo se comportan los LLM *frente a un modelo documental
especializado*— exige un modelo entrenado para responderse bien.

**Opción recomendada si se hace: un codificador pequeño para clasificación de tokens**
(estilo NER) sobre los campos deterministas, no un LLM instruido.

Razones:
- Es el baseline supervisado clásico de la literatura del área: comparable con lo publicado.
- Necesita **menos datos** que ajustar un LLM por instrucciones.
- **Entrena en horas** en el M4, no en días.
- No compite con la hipótesis: la refuerza, porque si el LLM zero-shot iguala a un modelo
  entrenado, ese es precisamente el hallazgo.

## 3. El cuello de botella es la anotación, no el cómputo

| Uso | Anotaciones necesarias | ¿Realista? |
|---|---|---|
| Evaluar (E1–E3) | ~300 artículos resolutivos | **Sí** — es el plan |
| Ajustar un codificador pequeño | ~800–1.500 | Ajustado, con ayuda |
| Ajustar un LLM por instrucciones (LoRA) | ~2.000+ | **No**, con tres asignaturas PBL encima |

Con 18 campos por artículo y doble anotación para calcular el acuerdo entre anotadores, cada
artículo cuesta minutos. Pasar de 300 a 1.500 multiplica por cinco el trabajo de la parte más
lenta del proyecto.

**Cómo se resuelve en la práctica: preanotación asistida.** Un modelo fuerte propone la
extracción y los anotadores corrigen. Multiplica el rendimiento por 3–5 y es una metodología
citable (*human-in-the-loop annotation*).

> **Trampa que hay que evitar:** si el mismo modelo que preanota es luego evaluado sobre esos
> datos, la evaluación queda sesgada a su favor. **El conjunto de prueba debe anotarse a mano,
> desde cero, sin preanotación.** Solo el conjunto de entrenamiento puede preanotarse.

## 4. Qué aguanta el hardware

MacBook Air **M4, 16 GB, sin ventilador**.

| Tarea | ¿Viable? |
|---|---|
| Inferencia de modelo abierto cuantizado 7–8B (Ollama / MLX) | **Sí** — es la vía para E4 sin coste de API |
| Ajuste fino de codificador pequeño (110M, tipo BERT/LayoutLM) sobre MPS | **Sí**, horas |
| LoRA sobre un LLM de 0,5–3B con MLX | Posible, lento; el Air **estrangula por temperatura** en cargas sostenidas |
| Ajuste fino completo de un 7B | **No**, no entra en 16 GB |
| Entrenar desde cero | No, y además es irrelevante para este trabajo |

Sin ventilador, cualquier entrenamiento largo baja de frecuencia. Para ajustes serios conviene
Colab o una máquina prestada, no el Air.

## 5. La alternativa que da casi todo el beneficio a coste casi cero

**Usar el gold standard como ejemplos *few-shot*, no como datos de entrenamiento.**

Se mete un puñado de ejemplos anotados en el prompt y se mide cómo cambia el desempeño según
cuántos: 0, 1, 5, 20 ejemplos. Eso:

- **usa los datos anotados** sin entrenar nada,
- produce una **ablación real** para el Cap. 4 (curva de desempeño frente a número de
  ejemplos), que es un resultado publicable,
- no cuesta tiempo de cómputo ni contradice la hipótesis,
- responde directamente a PI2 del plan original.

Es, con diferencia, la mejor relación entre valor para la tesis y esfuerzo.

## 6. Recomendación

1. **Núcleo (obligatorio):** E1, E2, E3 sin entrenamiento + ablación *few-shot* sobre número
   de ejemplos + ablación por calidad del texto de entrada.
2. **Extensión (si sobra tiempo tras el Cap. 4):** E4 como codificador pequeño ajustado sobre
   los campos deterministas, con preanotación asistida para llegar al volumen necesario.
3. **Descartado:** ajuste fino de LLM grandes, entrenamiento desde cero, y cualquier cosa que
   ponga el resultado del trabajo a depender de un entrenamiento que puede no converger.

Declarar E4 como extensión opcional en el anteproyecto, nunca como requisito: si no se llega,
el trabajo sigue completo.

## Convención de cada experimento

Una carpeta por experimento, con un `README.md` que registre: comando ejecutado, semilla,
versión exacta del modelo, fecha y hardware. Las tablas del Cap. 4 tienen que poder
regenerarse.
