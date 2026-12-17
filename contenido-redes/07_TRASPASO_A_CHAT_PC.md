# 07 · Traspaso de contexto (chat en la nube → chat en el PC)

> Documento autocontenido: léelo completo antes de seguir. Resume todo lo trabajado en una sesión de
> Claude en la nube el 2026-12-17.

## Qué quiere el usuario (con sus palabras, resumido)
- Retomar su proyecto de **contenido para redes sociales** tras una pausa: crear contenido en cantidad ("creación
  brutal"), **empezar a grabar videos** y **mejorar sus perfiles**.
- Necesita una **estrategia** y una **carpeta de memoria en su PC** para que Claude recuerde lo que quiere hacer.
- Ya tiene definido tema, audiencia y metas **en su PC** ("es un tema hablado ya"); desde la nube no se pudo leer.
  → **Tarea inmediata del chat del PC: leer esas notas y completar `01_perfil_y_objetivos.md`**, y ajustar
  `02_estrategia_contenido.md` con eso (hoy tiene supuestos).

## Lo que se hizo en esta sesión
1. **Análisis de un carrusel de referencia** (9 slides, cuenta @its.eminutri, "Hipertensión arterial en niños y
   adolescentes"): se vieron los 9 slides reales y el pie de foto. Resultado: `videos/ESTRUCTURA_CARRUSEL_EDUCATIVO.md`
   con la secuencia (Portada → ¿Qué es? → Factores → Clasificación con ejemplo → Prevención → Ampliación →
   Padres → Familia → Cierre), maquetas, paleta, estructura del pie de foto y plantilla de ficha.
2. **Carrusel de ejemplo nuevo** con esa estructura (tema: azúcares libres en niños, paleta menta/coral, marca
   `@tu.usuario` como marcador): `videos/carrusel-azucar/` → 9 PNG 1440×1440, `caption.md`, `carrusel.html`
   (fuente editable), `render.js` (genera los PNG con Playwright), `fuentes/` (Fredoka, Lilita One).
   El usuario vio las imágenes y le gustaron: "se pueden hacer cosas interesantes".
3. **Carpeta de memoria** `contenido-redes/` (00–06) con cuestionario, estrategia base, calendario, guía de
   producción de videos, banco de ideas y bitácora.

## Decisiones y aclaraciones
- La sesión en la nube **no puede leer las carpetas del PC** del usuario (aparecen en su lista de Remote Control
  pero el equipo no las ofrece a sesiones en la nube). Por eso este traspaso es por archivos.
- Todo está en el repositorio **público** `github.com/Misterobot22/Interfaz1`, rama `claude/funny-mendel-6fqcjb`.
  Ese repo es de otro proyecto (control remoto PC↔celular); el contenido se puso ahí de forma provisional.
  **No subir datos personales ni privados a un repo público**: conviene un repositorio privado o dejarlo solo en el PC.
- El carrusel de ejemplo usa **emojis como stickers** (prueba de concepto). Para uso real: ilustraciones propias.
- La estética de la referencia (lila) es de otra cuenta; se evitó copiar sus gráficos/marca: se usó su **estructura**.
- Los supuestos sobre el nicho (nutrición/salud con base en evidencia) **no están confirmados**.

## Cifras del carrusel de ejemplo (verificar antes de publicar)
OMS 2015: azúcares libres < 10 % de la energía (y < 5 % como recomendación condicional). Ejemplo de 1.600 kcal/día
(elegido solo para ilustrar): 40 g/10 cucharaditas y 20 g/5 cucharaditas. 1 cucharadita = 4 g = 16 kcal. Lata 330 ml
≈ 35 g (aproximado, varía por marca) → ≈ 12,8 kg/año. Fuente en el pie de foto: WHO (2015), *Guideline: Sugars intake
for adults and children*.

## Pendiente / siguientes pasos
1. Leer las notas del PC (tema, audiencia, metas, plataformas, equipo, horas) y completar `01_...`.
2. Auditar los perfiles actuales (checklist en `02_...` §6). *(Si hay conectores de analítica de redes disponibles en
   el chat del PC, se pueden usar para ver métricas reales.)*
3. Elegir los primeros 4 temas del banco de ideas, verificar evidencia y producir el **primer lote**
   (carrusel + video corto + stories por tema).
4. Adaptar el sistema de carruseles a la marca real (nombre de usuario, paleta, tipografías, ilustraciones).
5. Decidir dónde vive la carpeta (PC / repo privado propio).

## Prompt para pegar en el chat del PC
> Lee la carpeta `contenido-redes` (empieza por `00_LEEME_PRIMERO.md` y `07_TRASPASO_A_CHAT_PC.md`) y la carpeta
> `videos`. Es el trabajo previo de otra sesión. Luego lee mis notas de esta carpeta sobre mi tema, audiencia y
> metas, completa `01_perfil_y_objetivos.md` por mí (preguntándome solo lo que falte), ajusta la estrategia en
> `02_estrategia_contenido.md` y propón el primer lote de contenido. Al final actualiza
> `06_registro_de_sesiones.md`.
