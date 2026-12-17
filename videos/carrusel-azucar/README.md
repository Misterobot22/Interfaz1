# Carrusel de ejemplo: Azúcares libres en niños y adolescentes

Prueba de la estructura descrita en `../ESTRUCTURA_CARRUSEL_EDUCATIVO.md`, con otra paleta
(menta + coral) y otro tema. `@tu.usuario` es un marcador: reemplázalo en `carrusel.html`.

| Archivo | Qué es |
|---|---|
| `slide-01.png` … `slide-09.png` | Los 9 slides, 1440×1440 px, listos para subir |
| `caption.md` | Pie de foto con la misma secuencia + fuente + hashtags |
| `carrusel.html` | Fuente editable (HTML/CSS); todos los textos y colores están ahí |
| `render.js` | Genera los PNG desde el HTML: `node render.js` (necesita `playwright`) |
| `fuentes/` | Fredoka y Lilita One (SIL Open Font License) |

## Mapa slide → rol

1 Portada · 2 ¿Qué son? · 3 ¿Dónde se esconde? · 4 ¿Cuánto es suficiente? (con ejemplo numérico) ·
5 ¿Cómo reducirlo? · 6 Ampliación (bebidas) · 7 Qué hacer: padres · 8 Rol de la familia · 9 Cierre

## Cifras usadas (verificar antes de publicar)

- OMS (2015): azúcares libres **< 10 %** de la energía diaria; reducción a **< 5 %** como recomendación condicional.
- Ejemplo con **1.600 kcal/día** (cifra elegida solo como ejemplo; las necesidades varían con edad, sexo y actividad):
  10 % = 160 kcal ≈ 40 g ≈ 10 cucharaditas · 5 % = 80 kcal ≈ 20 g ≈ 5 cucharaditas.
- 1 cucharadita = 4 g = 16 kcal (1 g de azúcar ≈ 4 kcal).
- Lata de gaseosa 330 ml ≈ 35 g (**aproximado**, varía por marca) → 35 g × 365 días ≈ 12,8 kg/año.
- "Más caries y mayor riesgo de sobrepeso" se basa en la misma guía de la OMS.
- Los consejos de los slides 5–8 (agua, fruta entera, etiquetas, cepillado con flúor, comer sin pantallas)
  son recomendaciones generales de hábitos, no cifras de la guía.
