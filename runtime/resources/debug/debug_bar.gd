extends Control
## Horizontal gauge for one recorded number: a fill of value / span, an optional
## marker line, and an overflow notch when the value exceeds the span.
##
## The bar only shows the numbers it is given; callers pass recorded values.

const BAR_HEIGHT: float = 9.0

var value: float = 0.0:
	set(next):
		value = next
		queue_redraw()
## Value at the right end of the bar; display range only.
var span: float = 1.0:
	set(next):
		span = maxf(next, 0.0001)
		queue_redraw()
## Value the marker line sits at; negative hides it.
var marker: float = -1.0:
	set(next):
		marker = next
		queue_redraw()
var color: Color = Color(0.5, 0.8, 1.0):
	set(next):
		color = next
		queue_redraw()
## Draws an outline and full-strength fill (the winning candidate, a clamped demand).
var highlighted: bool = false:
	set(next):
		highlighted = next
		queue_redraw()

func _init(bar_width: float = 120.0, bar_height: float = BAR_HEIGHT) -> void:
	custom_minimum_size = Vector2(bar_width, bar_height)
	size_flags_vertical = Control.SIZE_SHRINK_CENTER
	size_flags_horizontal = Control.SIZE_EXPAND_FILL
	mouse_filter = Control.MOUSE_FILTER_IGNORE

## Filled share of the bar, 0..1.
func fraction() -> float:
	return clampf(value / span, 0.0, 1.0)

## Marker position as a share of the bar, or -1 when hidden.
func marker_fraction() -> float:
	return clampf(marker / span, 0.0, 1.0) if marker >= 0.0 else -1.0

func overflows() -> bool:
	return value > span

func _draw() -> void:
	var area: Rect2 = Rect2(Vector2.ZERO, size)
	draw_rect(area, Color(1, 1, 1, 0.1))
	var fill: Color = color if highlighted else Color(color, 0.55)
	draw_rect(Rect2(area.position, Vector2(area.size.x * fraction(), area.size.y)), fill)
	if overflows():
		var tip: float = area.size.x
		draw_colored_polygon(PackedVector2Array([Vector2(tip - 5, 0), Vector2(tip, area.size.y * 0.5), Vector2(tip - 5, area.size.y)]), Color(1, 1, 1))
	if marker >= 0.0:
		var x: float = clampf(roundf(area.size.x * marker_fraction()), 1.0, area.size.x - 1.0)
		draw_line(Vector2(x, 0), Vector2(x, area.size.y), Color(1, 1, 1), 2.0)
	if highlighted:
		draw_rect(area, Color(1, 1, 1, 0.9), false, 1.0)
