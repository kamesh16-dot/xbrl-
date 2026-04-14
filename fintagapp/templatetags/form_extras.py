from django import template

register = template.Library()

@register.filter
def field_value(values_dict, key):
    """
    Safely fetch value from dynamic field_values dict
    """
    if not values_dict:
        return ""
    return values_dict.get(key, "")
