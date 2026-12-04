---
layout: default
title: Дайджест ETF
---

# Дайджест новостей об ETF и фондах

Нейтральная ежедневная сводка по отслеживаемым фондам и темам: процентные ставки и инфляция, регулирование фондов, комиссии, дивиденды, запуск и закрытие фондов, золото, облигации.

*Информационный материал, не инвестиционная рекомендация.*

{% assign latest = site.posts.first %}
{% if latest %}
## Последний выпуск: {{ latest.date | date: "%d.%m.%Y" }}

{{ latest.content }}

## Все выпуски

<ul>
  {% for post in site.posts %}
    <li><a href="{{ post.url | relative_url }}">{{ post.date | date: "%d.%m.%Y" }}</a></li>
  {% endfor %}
</ul>
{% else %}
Пока нет выпусков.
{% endif %}
