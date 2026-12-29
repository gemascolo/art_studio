extends SceneTree

func _initialize():
	call_deferred("check")

func check():
	var cards = CardDatabase.new()
	cards.load_all_cards()
	var heroes = HeroDatabase.new()
	heroes.load_all_heroes()
	var loaded := []
	for card in cards.all_cards() + heroes.all_heroes():
		if card.card_type != "creature":
			continue
		var unit = load("res://scenes/battle/UnitSprite.tscn").instantiate()
		root.add_child(unit)
		unit.setup(CardInstance.new(card, 1), Color.BLUE, true)
		if unit.get_node("Figure").studio_sprite:
			loaded.append(("Heroes-" if card is HeroDefinition else "Creatures-") + card.id)
		unit.free()
	print("SPRITES ", JSON.stringify(loaded))
	quit()
