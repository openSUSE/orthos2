from rest_framework import serializers

from orthos2.data.models import JournalEntry


class JournalEntrySerializer(serializers.ModelSerializer[JournalEntry]):
    class Meta:  # type: ignore
        model = JournalEntry
        exclude = ["machine"]
