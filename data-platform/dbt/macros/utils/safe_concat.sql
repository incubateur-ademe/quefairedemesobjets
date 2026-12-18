{% macro safe_concat(field_list,separator='') %}
  {# Takes an input list and generates a concat() statement with each argument in the list safe_casted to a string and wrapped in an ifnull() #}
  btrim(
    concat_ws(
      '{{ separator }}',
      {% for f in field_list %}
        NULLIF({{ f }}::text, '')
      {% if not loop.last %}, {% endif %}
    {% endfor %}
    )
  )
{% endmacro %}