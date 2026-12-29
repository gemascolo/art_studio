extends SceneTree

func definition(card: Resource) -> Dictionary:
	var fields := {}
	for prop in card.get_property_list():
		if prop.usage & PROPERTY_USAGE_SCRIPT_VARIABLE and prop.usage & PROPERTY_USAGE_STORAGE:
			fields[prop.name] = card.get(prop.name)
	return fields

func _initialize() -> void:
	var rows := []
	var cards := CardDatabase.new()
	cards.load_all_cards()
	for card in cards.all_cards():
		if card.card_type == "creature":
			rows.append(["Creatures", card.id, card.card_name, card.race, card.color, definition(card)])
	var heroes := HeroDatabase.new()
	heroes.load_all_heroes()
	for hero in heroes.all_heroes():
		rows.append(["Heroes", hero.id, hero.card_name, hero.race, hero.hero_class, definition(hero)])
	for id in BuildingDatabase.ORDER:
		rows.append(["Buildings", id, BuildingDatabase.display_name(id), "", ""])
	var output := FileAccess.open(OS.get_cmdline_user_args()[0], FileAccess.WRITE)
	output.store_string(JSON.stringify(rows))
	output.close()
	quit()
